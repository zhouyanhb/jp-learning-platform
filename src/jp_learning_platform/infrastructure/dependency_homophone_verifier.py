"""Validate homophone alternatives through their grammatical neighbours."""
from dataclasses import dataclass
from math import exp, log, isfinite
from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer


# Display categories shared by the audit, review evaluator and case evaluator.
# The verifier's own ``reason`` stays in reports: categories never replace it.
STATE_SUPPORTED = "supported"
STATE_INCONCLUSIVE = "inconclusive"
STATE_STRUCTURE_STOPPED = "structure_stopped"        # no usable neighbour, anchor/role/attachment/context changed
STATE_ANALYSIS_UNAVAILABLE = "analysis_unavailable"  # the dependency parser could not run
STATE_SCORE_UNAVAILABLE = "score_unavailable"        # a neighbour's model score was missing
STATE_NOT_CHECKED = "not_checked"                    # not run: budget, selection, unconfirmed reading
DEPENDENCY_STATES = frozenset({STATE_SUPPORTED, STATE_INCONCLUSIVE, STATE_STRUCTURE_STOPPED,
                               STATE_ANALYSIS_UNAVAILABLE, STATE_SCORE_UNAVAILABLE, STATE_NOT_CHECKED})
_STATE_BY_REASON = {
    "dependency_analysis_unavailable": STATE_ANALYSIS_UNAVAILABLE,
    "missing_dependency_context_score": STATE_SCORE_UNAVAILABLE,
    "missing_dependency_anchor": STATE_STRUCTURE_STOPPED,
    "dependency_role_changed": STATE_STRUCTURE_STOPPED,
    "dependency_attachment_changed": STATE_STRUCTURE_STOPPED,
    "dependency_context_changed": STATE_STRUCTURE_STOPPED,
    "missing_lexical_dependency_context": STATE_STRUCTURE_STOPPED,
    "dependency_context_inconclusive": STATE_INCONCLUSIVE,
    "dependency_context_supported": STATE_SUPPORTED,
}


def dependency_state(reason: str | None, accepted: bool | None = None) -> str:
    """Category of one verifier outcome. Unknown or missing reasons are not_checked."""
    state = _STATE_BY_REASON.get(reason, STATE_NOT_CHECKED)
    if state == STATE_SUPPORTED and accepted is not True:
        return STATE_NOT_CHECKED
    if state == STATE_INCONCLUSIVE and accepted is not False:
        return STATE_NOT_CHECKED
    return state


def item_dependency_state(item) -> str:
    """Category for a recorded candidate, including reports from older schemas."""
    if item.get("dependency_budget_reason") or item.get("dependency_status") == "model_budget_exhausted":
        return STATE_NOT_CHECKED
    state = dependency_state(item.get("dependency_reason"), item.get("dependency_accepted"))
    recorded = item.get("dependency_status")
    # Earlier audit reports recorded these two verifier outcomes as not_checked
    # even though the verifier ran. Recover the reason only when no budget was
    # exhausted; never infer a positive verdict from a not_checked record.
    if recorded == STATE_NOT_CHECKED and item.get("dependency_reason") in {
        "missing_dependency_context_score", "missing_lexical_dependency_context"
    }:
        return state
    # A record whose stored category contradicts its own reason is not trusted.
    if recorded in DEPENDENCY_STATES and recorded != state:
        return STATE_NOT_CHECKED
    if state in {STATE_SUPPORTED, STATE_INCONCLUSIVE}:
        ratio = item.get('dependency_ratio')
        if not isinstance(ratio, (int, float)) or isinstance(ratio, bool) or not isfinite(ratio) or ratio <= 0:
            return STATE_NOT_CHECKED
    return state


@dataclass(frozen=True)
class DependencyVerification:
    accepted: bool
    reason: str
    evidence: tuple[str, ...] = ()
    context_ratio: float | None = None


@dataclass(frozen=True)
class DependencyHomophoneVerifier:
    syntax_analyzer: object | None = None
    minimum_context_ratio: float = 1.25
    minimum_neighbor_ratio: float = .5
    maximum_neighbors: int = 4

    def __post_init__(self):
        if not isfinite(self.minimum_context_ratio) or self.minimum_context_ratio <= 1:
            raise ValueError("minimum_context_ratio must exceed 1.0.")
        if not 0 < self.minimum_neighbor_ratio <= 1:
            raise ValueError("minimum_neighbor_ratio must be in (0, 1].")
        if self.maximum_neighbors < 1:
            raise ValueError("maximum_neighbors must be positive.")

    def cache_fingerprint_identity(self) -> str:
        """The default parser (GiNZA) decides acceptance, so its version matters."""
        from jp_learning_platform.infrastructure.analysis_environment import (
            ginza_environment_identity,
        )

        return ginza_environment_identity() if self.syntax_analyzer is None else "custom-syntax"

    def verify(self, text, target, replacement, generator):
        from jp_learning_platform.infrastructure.homophone_resolver import HomophoneTarget
        analyzer = self.syntax_analyzer or GinzaDisplaySyntaxAnalyzer()
        changed = text[:target.start] + replacement + text[target.end:]
        delta = len(replacement) - (target.end-target.start)
        try:
            before = analyzer.analyze_dependencies(text)
            after = analyzer.analyze_dependencies(changed)
        except (RuntimeError, ValueError, LookupError):
            return DependencyVerification(False,'dependency_analysis_unavailable')
        def anchor(tokens, end):
            content = [t for t in tokens if t.start < end and t.end > target.start
                       and t.part_of_speech in {'NOUN','PROPN','VERB','ADJ','ADV'}]
            return max(content,key=lambda t:min(t.end,end)-max(t.start,target.start)) if content else None
        original=anchor(before,target.end); candidate=anchor(after,target.start+len(replacement))
        if original is None or candidate is None:
            return DependencyVerification(False,'missing_dependency_anchor')
        if (original.part_of_speech,original.relation)!=(candidate.part_of_speech,candidate.relation):
            return DependencyVerification(False,'dependency_role_changed')
        neighbours=[t for t in before if t.part_of_speech in {'NOUN','PROPN','VERB','ADJ','ADV'}
                    and (t.head_start==original.start or t.start==original.head_start)
                    and not (t.start < target.end and t.end > target.start)]
        neighbours=sorted(neighbours,key=lambda t:abs(t.start-target.start))[:self.maximum_neighbors]
        if not neighbours:
            return DependencyVerification(False,'missing_lexical_dependency_context')
        ratios=[]; evidence=[]
        for token in neighbours:
            start=token.start + (delta if token.start >= target.end else 0)
            end=token.end + (delta if token.start >= target.end else 0)
            mapped=next((t for t in after if t.start==start and t.end==end),None)
            if mapped is None or mapped.relation!=token.relation:
                return DependencyVerification(False,'dependency_context_changed')
            connected=(mapped.head_start==candidate.start or mapped.start==candidate.head_start)
            if not connected:
                return DependencyVerification(False,'dependency_attachment_changed')
            surface=text[token.start:token.end]
            old_target=HomophoneTarget(surface,'',(),token.start,token.end)
            new_target=HomophoneTarget(surface,'',(),start,end)
            old_score=generator.score_for(text,old_target,surface)
            new_score=generator.score_for(changed,new_target,surface)
            if (old_score is None or new_score is None or not isfinite(old_score)
                    or not isfinite(new_score) or old_score<=0 or new_score<=0):
                return DependencyVerification(False,'missing_dependency_context_score')
            ratio=new_score/old_score;ratios.append(ratio)
            evidence.append(f'{token.relation}:{surface}:{old_score:.6g}->{new_score:.6g}')
        combined=exp(sum(log(r) for r in ratios)/len(ratios))
        accepted=(combined>=self.minimum_context_ratio and min(ratios)>=self.minimum_neighbor_ratio)
        return DependencyVerification(accepted,
            'dependency_context_supported' if accepted else 'dependency_context_inconclusive',
            tuple(evidence),combined)
