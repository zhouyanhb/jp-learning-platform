"""Bounded, independent homophone evidence collected after formal decisions."""
from __future__ import annotations

from time import monotonic
from collections import Counter


from jp_learning_platform.infrastructure.dependency_homophone_verifier import dependency_state

_NEIGHBOURS = 4  # DependencyHomophoneVerifier.maximum_neighbors default


class ShadowSelectionError(ValueError):
    """Explicit selectors did not identify an allowed set of targets."""


def _value(item, name):
    return item.get(name) if isinstance(item, dict) else getattr(item, name)


def expand_rejected_decision_targets(segments, audits, decisions, analyzer):
    """Add rejected inflected decisions after the existing audit targets.

    The original sentence and exact morpheme boundary provide POS; rejected
    decisions with ambiguous or incompatible morphology remain visible as
    selection diagnostics rather than being guessed.
    """
    from jp_learning_platform.infrastructure.homophone_resolver import _is_inflected_content_morpheme
    from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit

    texts = {(segment.position, i): sentence.text for segment in segments
             for i, sentence in enumerate(segment.sentences)}
    seen = {(a.segment_position, a.sentence_index, a.target_start, a.target_end, a.surface)
            for a in audits if a.reason == 'inflected_candidate_not_generated'}
    cache = {}
    added = []
    diagnostics = Counter()
    for decision in decisions:
        if _value(decision, 'accepted'):
            continue
        pos, index = _value(decision, 'segment_position'), _value(decision, 'sentence_index')
        start, end, surface = (_value(decision, 'target_start'), _value(decision, 'target_end'),
                               _value(decision, 'original_text'))
        text = texts.get((pos, index))
        if (text is None or not isinstance(start, int) or not isinstance(end, int)
                or not isinstance(surface, str) or not (0 <= start < end <= len(text))
                or text[start:end] != surface):
            diagnostics['invalid_source_span'] += 1
            continue
        key = (pos, index, start, end, surface)
        if key in seen:
            diagnostics['already_present'] += 1
            continue
        sentence_key = (pos, index)
        if sentence_key not in cache:
            cache[sentence_key] = analyzer.analyze(text)
        matching = [m for m in cache[sentence_key]
                    if m.start == start and m.end == end and m.surface == surface]
        if len(matching) != 1:
            diagnostics['morpheme_boundary_mismatch'] += 1
            continue
        morpheme = matching[0]
        if not _is_inflected_content_morpheme(morpheme):
            diagnostics['not_inflected_content'] += 1
            continue
        if _value(decision, 'reading') != morpheme.reading:
            diagnostics['reading_mismatch'] += 1
            continue
        seen.add(key)
        added.append(HomophoneCandidateGenerationAudit(pos, index, surface, morpheme.reading,
                     morpheme.part_of_speech, start, end, 'formal_rejected_inflected_decision'))
    diagnostics['added'] = len(added)
    return (*audits, *added), dict(diagnostics)


def expand_compound_noun_targets(segments, audits, analyzer):
    """Append audited nominal targets with a dictionary-supported decomposition."""
    from sudachipy import dictionary
    from jp_learning_platform.infrastructure.homophone_compound_candidates import assess_compound_decompositions
    from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit

    texts = {(segment.position, i): sentence.text for segment in segments
             for i, sentence in enumerate(segment.sentences)}
    seen = {(a.segment_position, a.sentence_index, a.target_start, a.target_end, a.surface)
            for a in audits if a.reason in {'inflected_candidate_not_generated',
                                           'formal_rejected_inflected_decision', 'compound_noun_shadow_target'}}
    counts = Counter()
    added = []
    cache = {}
    lexicon = dictionary.Dictionary()
    try:
        for a in audits:
            if a.reason not in {'no_same_reading_lexical_candidate', 'prefilter_target_limit'}:
                continue
            key = (a.segment_position, a.sentence_index, a.target_start, a.target_end, a.surface)
            if key in seen:
                counts['already_present'] += 1
                continue
            text = texts.get(key[:2])
            if text is None or not (0 <= a.target_start < a.target_end <= len(text)) or text[a.target_start:a.target_end] != a.surface:
                counts['invalid_source_span'] += 1
                continue
            if key[:2] not in cache:
                cache[key[:2]] = analyzer.analyze(text)
            matches = [m for m in cache[key[:2]] if m.start == a.target_start and m.end == a.target_end and m.surface == a.surface]
            if len(matches) != 1:
                counts['morpheme_boundary_mismatch'] += 1
                continue
            m = matches[0]
            if m.part_of_speech[0] != '名詞':
                counts['not_noun'] += 1
                continue
            if m.reading != a.reading:
                counts['reading_mismatch'] += 1
                continue
            decompositions, assessment = assess_compound_decompositions(m.surface, m.reading, lexicon)
            if not decompositions:
                counts['no_supported_compound_decomposition'] += 1
                continue
            counts['added_' + assessment['status']] += 1
            seen.add(key)
            added.append(HomophoneCandidateGenerationAudit(a.segment_position, a.sentence_index,
                m.surface, m.reading, m.part_of_speech, m.start, m.end, 'compound_noun_shadow_target'))
        counts['added'] = len(added)
        return (*audits, *added), dict(counts)
    finally:
        lexicon.close()


def _resolved_target_context(original, resolved, audit, decisions):
    """Map an input target into the verified formal output; never guess overlaps."""
    def was_applied(decision):
        from jp_learning_platform.homophone_artifact_mode import decision_applied, LEGACY_UNRECORDED
        from dataclasses import asdict, is_dataclass
        payload = asdict(decision) if is_dataclass(decision) else decision
        return decision_applied(payload, LEGACY_UNRECORDED)[0]
    changes = sorted((d for d in decisions if was_applied(d)
                      and _value(d, 'segment_position') == audit.segment_position
                      and _value(d, 'sentence_index') == audit.sentence_index),
                     key=lambda d: _value(d, 'target_start'))
    cursor = 0
    pieces = []
    shift = 0
    overlap = False
    for change in changes:
        start, end = _value(change, 'target_start'), _value(change, 'target_end')
        before, after = _value(change, 'original_text'), _value(change, 'selected_text')
        if (start is None or end is None or not isinstance(before, str) or not isinstance(after, str)
                or not (cursor <= start < end <= len(original)) or original[start:end] != before):
            return None, 'formal_context_invalid'
        pieces.extend((original[cursor:start], after))
        cursor = end
        if start < audit.target_end and end > audit.target_start:
            overlap = True
        elif end <= audit.target_start:
            shift += len(after) - (end - start)
    pieces.append(original[cursor:])
    if ''.join(pieces) != resolved:
        return None, 'formal_context_mismatch'
    if overlap:
        return None, 'target_changed_by_formal_correction'
    start = audit.target_start + shift
    end = audit.target_end + shift
    if start < 0 or resolved[start:end] != audit.surface:
        return None, 'formal_target_mismatch'
    return (start, end), None


def estimated_target_call_limit(candidate_limit, neighbours=_NEIGHBOURS):
    """Upper-bound estimate for one fully evaluated target: 1 + N * (1 + 2K).

    Real use is lower or equal: fewer neighbours, early stops and cached scores
    all reduce it, so it is a budget estimate, never a promised call count.
    """
    return 1 + candidate_limit * (1 + 2 * neighbours)


def resolve_target_call_limit(target_model_call_limit, candidate_limit, model_call_limit):
    """Effective per-target budget and where it came from (never above the global one)."""
    if target_model_call_limit is None:
        return min(model_call_limit, estimated_target_call_limit(candidate_limit)), 'derived'
    return target_model_call_limit, 'explicit'


def failure_report(kind, error_type, message, config=None):
    """Same top-level shape as a completed report; unknown quantities are None, not 0."""
    return {'status': kind, 'error': {'type': error_type, 'message': message},
            'config': config, 'target_counts': None, 'selected_targets': None,
            'model_calls': None, 'elapsed_seconds': None, 'targets': []}


def run_shadow_audit(segments, audits, *, model_id, device, top_k, limit,
                     positions, candidate_limit, model_call_limit,
                     generator=None, verifier=None, sentence_index=None,
                     target_offset=None, target_surface=None, target_model_call_limit=None,
                     coverage_only=False, score_unconfirmed_readings=False, call_counter=None,
                     resolved_segments=None, decisions=()):
    from jp_learning_platform.infrastructure.homophone_resolver import (
        BertMaskedLanguageHomophoneCandidateGenerator, HomophoneTarget,
    )
    from jp_learning_platform.infrastructure.dependency_homophone_verifier import DependencyHomophoneVerifier

    started = monotonic()
    if min(limit, candidate_limit, model_call_limit) < 1 or (target_model_call_limit is not None and target_model_call_limit < 1):
        raise ValueError('Shadow audit limits must be positive.')
    target_model_call_limit, target_limit_source = resolve_target_call_limit(
        target_model_call_limit, candidate_limit, model_call_limit)
    relevant = [a for a in audits if a.reason in {'inflected_candidate_not_generated', 'formal_rejected_inflected_decision', 'compound_noun_shadow_target'}]
    filtered = [a for a in relevant if (not positions or a.segment_position in positions)
                and (sentence_index is None or a.sentence_index == sentence_index)
                and (target_offset is None or a.target_start == target_offset)
                and (target_surface is None or a.surface == target_surface)]
    if positions or sentence_index is not None or target_offset is not None or target_surface is not None:
        if not filtered:
            raise ShadowSelectionError('No shadow target matches the supplied selectors.')
        if len(filtered) > limit:
            raise ShadowSelectionError(f'Selectors match {len(filtered)} targets but the limit is {limit}; narrow the selectors or increase the limit.')
    selected_audits = filtered[:limit]
    generator = generator or BertMaskedLanguageHomophoneCandidateGenerator(model_id=model_id, device=device, top_k=top_k)
    verifier = verifier or DependencyHomophoneVerifier()
    # A caller-owned counter is charged when each call happens, so calls made
    # before an exception still count against a batch-wide budget.
    counter = call_counter if call_counter is not None else {'calls': 0}
    first_call = counter['calls']
    target_calls = 0
    budget_reason = None

    class BudgetedScorer:
        def score_for(self, text, target, replacement):
            nonlocal target_calls, budget_reason
            if counter['calls'] >= model_call_limit:
                budget_reason = 'global_budget_exhausted'
                return None
            if target_calls >= target_model_call_limit:
                budget_reason = 'target_budget_exhausted'
                return None
            counter['calls'] += 1
            target_calls += 1
            return generator.score_for(text, target, replacement)

    scorer = BudgetedScorer()
    texts = {(seg.position, i): sentence.text for seg in segments for i, sentence in enumerate(seg.sentences)}
    resolved_texts = ({(seg.position, i): sentence.text for seg in resolved_segments
                       for i, sentence in enumerate(seg.sentences)}
                      if resolved_segments is not None else None)
    results = []
    for audit in selected_audits:
        target_calls = 0
        budget_reason = None
        row = {'segment_position': audit.segment_position, 'sentence_index': audit.sentence_index,
               'start': audit.target_start, 'end': audit.target_end, 'surface': audit.surface,
               'reading': audit.reading, 'formal_reason': audit.reason}
        matching_decisions = [d for d in decisions if _value(d, 'segment_position') == audit.segment_position
                              and _value(d, 'sentence_index') == audit.sentence_index
                              and _value(d, 'target_start') == audit.target_start
                              and _value(d, 'target_end') == audit.target_end
                              and _value(d, 'original_text') == audit.surface]
        row['formal_decision_reasons'] = [_value(d, 'reason') for d in matching_decisions]
        row['source_audit_reasons'] = [a.reason for a in audits
                                       if a.segment_position == audit.segment_position
                                       and a.sentence_index == audit.sentence_index
                                       and a.target_start == audit.target_start and a.target_end == audit.target_end
                                       and a.surface == audit.surface and a.reason != 'compound_noun_shadow_target']
        row['formal_decisions'] = [
            {'accepted': _value(d, 'accepted'), 'reason': _value(d, 'reason'),
             'candidates': [_value(candidate, 'text') for candidate in (_value(d, 'candidates') or ())]}
            for d in matching_decisions
        ]
        text = texts.get((audit.segment_position, audit.sentence_index))
        if text is None or text[audit.target_start:audit.target_end] != audit.surface:
            row.update(status='source_mismatch', model_calls=0, budget_reasons=[])
            results.append(row)
            continue
        scoring_start, scoring_end = audit.target_start, audit.target_end
        row['source_sentence'] = text
        if resolved_texts is not None:
            resolved = resolved_texts.get((audit.segment_position, audit.sentence_index))
            if resolved is None:
                mapped, error = None, 'formal_context_missing'
            else:
                mapped, error = _resolved_target_context(text, resolved, audit, decisions)
            if error:
                row.update(status=error, scoring_context='formal_output', scoring_sentence=resolved,
                           scoring_start=None, scoring_end=None, model_calls=0, budget_reasons=[])
                results.append(row)
                continue
            scoring_start, scoring_end = mapped
            text = resolved
            row['scoring_context'] = 'formal_output'
        else:
            row['scoring_context'] = 'input_before_correction'
        row.update(scoring_sentence=text, scoring_start=scoring_start, scoring_end=scoring_end)
        target = HomophoneTarget(audit.surface, audit.reading, audit.part_of_speech,
                                 scoring_start, scoring_end)
        evidence = {}
        if isinstance(generator, BertMaskedLanguageHomophoneCandidateGenerator):
            if audit.reason == 'compound_noun_shadow_target':
                from jp_learning_platform.infrastructure.homophone_compound_candidates import compound_contextual_candidates
                contextual, generation_evidence = compound_contextual_candidates(generator, text, target)
            else:
                from jp_learning_platform.infrastructure.homophone_context_candidates import contextual_candidates
                contextual, generation_evidence = contextual_candidates(generator, text, target)
            evidence = {item['text']: item for item in contextual}
            candidates = tuple(evidence)
        else:
            candidates = tuple(generator.inflected_lexical_candidates_for(target))
            generation_evidence = {'status': 'legacy_generator'}
        row['candidate_generation'] = {'status': generation_evidence['status'] if generation_evidence['status'] not in ('completed', 'legacy_generator') else 'completed', 'count': len(candidates),
                                       'reading_filter': 'inside_generator',
                                       'unscored_due_to_candidate_limit': max(0, len(candidates) - candidate_limit),
                                       'selection_order': 'generator_order',
                                       'contextual_evidence': generation_evidence}
        row['candidates'] = []
        # The candidate limit bounds scoring work, so it counts only candidates
        # that would actually be scored. Every candidate stays in the report with
        # the reason it was or was not scored.
        plan = {}
        slots = 0
        for candidate in candidates:
            unconfirmed = evidence.get(candidate, {}).get('reading_evidence', {}).get('review_required', False)
            if unconfirmed and not score_unconfirmed_readings:
                plan[candidate] = 'reading_review_required'
            elif slots < candidate_limit:
                # With the shadow-only switch an unconfirmed reading costs scoring
                # calls like any candidate, so it uses a slot.
                plan[candidate] = 'selected'
                slots += 1
            else:
                plan[candidate] = 'candidate_limit'
        unconfirmed_all = [c for c in candidates if evidence.get(c, {}).get('reading_evidence', {}).get('review_required', False)]
        row['candidate_generation']['scoring_candidate_limit'] = candidate_limit
        row['candidate_generation']['unscored_due_to_candidate_limit'] = sum(v == 'candidate_limit' for v in plan.values())
        row['candidate_generation']['unconfirmed_reading_candidates'] = len(unconfirmed_all)
        row['candidate_generation']['unconfirmed_reading_selected'] = sum(plan[c] == 'selected' for c in unconfirmed_all)
        original = scorer.score_for(text, target, target.text) if slots and not coverage_only else None
        for candidate in candidates:
            record = {'text': candidate, 'score': None, 'score_status': 'not_scored',
                      'dependency_status': 'not_checked', 'dependency_accepted': None}
            if candidate in evidence:
                record.update(reading_evidence=evidence[candidate]['reading_evidence'],
                              morphology_evidence=evidence[candidate]['morphology_evidence'],
                              review_required=evidence[candidate]['reading_evidence']['review_required'])
                if record['review_required']:
                    # Dictionary readings are not audio evidence and a model score
                    # cannot confirm one: these candidates never authorise replacement.
                    record.update(automatic_replacement_allowed=False,
                                  score_scope='shadow_only_unconfirmed_reading')
            row['candidates'].append(record)
            if plan[candidate] != 'selected':
                record['score_status'] = plan[candidate]
                if plan[candidate] == 'reading_review_required':
                    record['review_required'] = True
                continue
            if coverage_only:
                record['score_status'] = 'coverage_only'
                continue
            score = scorer.score_for(text, target, candidate)
            if budget_reason:
                record['score_status'] = budget_reason
                continue
            record.update(score=score, score_status='scored' if score is not None else 'score_unavailable')
            if score is None or original is None:
                continue
            if audit.reason == 'compound_noun_shadow_target':
                # The dependency verifier compares token anchors. A compound may
                # split differently after substitution, so it cannot yet compare
                # the whole phrase without misclassifying tokenization as syntax.
                record.update(dependency_status='not_checked',
                              dependency_reason='compound_dependency_alignment_unavailable')
                continue
            verdict = verifier.verify(text, target, candidate, scorer)
            record.update(dependency_reason=verdict.reason,
                          dependency_evidence=list(verdict.evidence), dependency_ratio=verdict.context_ratio)
            if budget_reason:
                record.update(dependency_status='not_checked', dependency_budget_reason=budget_reason)
                continue
            state = dependency_state(verdict.reason, verdict.accepted)
            record['dependency_status'] = state
            if state == 'supported':
                record['dependency_accepted'] = True
            elif state == 'inconclusive':
                record['dependency_accepted'] = False
        row['candidate_generation']['unconfirmed_reading_scored'] = sum(
            1 for item in row['candidates'] if item.get('review_required') is True and item.get('score_status') == 'scored')
        budget_names = {'global_budget_exhausted', 'target_budget_exhausted'}
        budget_reasons = sorted({reason for item in row['candidates']
                                 for reason in (item['score_status'], item.get('dependency_budget_reason'))
                                 if reason in budget_names})
        partial_budget = bool(budget_reasons)
        row.update(original_score=original, model_calls=target_calls, budget_reasons=budget_reasons,
                   status=(generation_evidence['status'] if generation_evidence['status'] not in ('completed', 'legacy_generator') else
                           'no_candidates_after_reading_filter' if not candidates else
                           'partial_budget' if partial_budget else
                           'completed_with_truncation' if row['candidate_generation']['unscored_due_to_candidate_limit'] else 'completed'))
        results.append(row)
    return {'status': 'completed',
            'config': {'target_limit': limit, 'segment_positions': list(positions),
                       'candidates_per_target': candidate_limit, 'model_call_limit': model_call_limit,
                       'target_model_call_limit': target_model_call_limit,
                       'target_model_call_limit_source': target_limit_source,
                       'coverage_only': coverage_only,
                       'scoring_context': 'formal_output' if resolved_texts is not None else 'input_before_correction',
                       'score_unconfirmed_readings': score_unconfirmed_readings,
                       'model_id': model_id, 'sentence_index': sentence_index,
                       'target_offset': target_offset, 'target_surface': target_surface},
            'target_counts': {'eligible': len(relevant), 'matching': len(filtered),
                              'selected': len(selected_audits), 'not_selected': len(relevant)-len(selected_audits)},
            'selected_targets': len(selected_audits), 'model_calls': counter['calls'] - first_call,
            'elapsed_seconds': monotonic() - started, 'targets': results}
