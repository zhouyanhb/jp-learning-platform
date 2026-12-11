"""Contextual dependency costs for Japanese subtitle display boundaries."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import sys


@dataclass(frozen=True)
class DependencyToken:
    start: int
    end: int
    head_start: int
    head_end: int
    relation: str
    part_of_speech: str


@lru_cache(maxsize=1)
def _pipeline():
    try:
        import spacy
        return spacy.load('ja_ginza')
    except (ImportError, OSError) as error:
        raise RuntimeError(
            f"Japanese subtitle syntax could not load in {sys.executable}: {error}. "
            f'Install with: "{sys.executable}" -m pip install -e ".[subtitle-syntax]"'
        ) from error


def check_display_syntax_dependencies() -> None:
    """Load the parser before any expensive audio processing starts."""
    _pipeline()


class GinzaDisplaySyntaxAnalyzer:
    """Parse the whole sentence so heads retain both left and right context."""

    def cache_fingerprint_identity(self) -> str:
        from jp_learning_platform.infrastructure.analysis_environment import ginza_environment_identity

        return ginza_environment_identity()

    def analyze_dependencies(self, text: str) -> tuple[DependencyToken, ...]:
        return tuple(DependencyToken(
            token.idx, token.idx + len(token.text), token.head.idx,
            token.head.idx + len(token.head.text), token.dep_, token.pos_,
        ) for token in _pipeline()(text))


def enumeration_boundaries(text: str, tokens: tuple[DependencyToken, ...]
                           ) -> tuple[frozenset[int], frozenset[int], frozenset[int]]:
    """Distinguish nominal list items from complete example clauses.

    GiNZA labels the same とか as either case+case or case+mark. Use
    the attached suffix and its governor together, rather than that unstable
    POS distinction. A connective inside an enumerated clause belongs to
    that example, not to the preceding one.
    """
    clauses, nominals, internal = set(), set(), set()
    clause_hosts = {}
    for host in tokens:
        closure = {host.start}
        while True:
            extra = {t.start for t in tokens if t.head_start in closure
                     and t.start >= host.end
                     and t.relation in {'aux', 'cop', 'mark', 'case', 'fixed', 'punct'}}
            if extra <= closure:
                break
            closure |= extra
        ending = max(t.end for t in tokens if t.start in closure)
        suffix = text[host.end:ending].rstrip('、, ').strip()
        if not suffix.endswith('とか'):
            continue
        children = [t for t in tokens if t.head_start == host.start and t.start != host.start]
        is_predicate = (host.part_of_speech in {'VERB', 'ADJ', 'AUX'}
                        or host.part_of_speech == 'NOUN'
                        and any(t.relation in {'cop', 'aux'} for t in children))
        if not is_predicate:
            if host.part_of_speech in {'NOUN', 'PROPN'}:
                nominals.add(ending)
            continue
        if host.relation not in {'advcl', 'conj', 'parataxis', 'ROOT'}:
            continue
        clauses.add(ending)
        clause_hosts[host.start] = ending
        for child in children:
            if child.relation != 'advcl':
                continue
            # A preceding enumerated example may itself attach as advcl;
            # its PART/case suffix is not an internal connective.
            marks = [t for t in tokens if t.head_start == child.start
                     and t.relation == 'mark' and t.part_of_speech == 'SCONJ']
            for mark in marks:
                end = mark.end
                for punct in tokens:
                    if punct.start == end and punct.part_of_speech == 'PUNCT':
                        end = punct.end
                internal.add(end)
    by_start = {t.start: t for t in tokens}
    for start, ending in clause_hosts.items():
        current = by_start[start]
        ancestors, seen = [], {start}
        while current.head_start not in seen and current.head_start in by_start:
            current = by_start[current.head_start]
            ancestors.append(current)
            seen.add(current.start)
        nested_clause = any(a.relation == 'advcl' and any(
            t.head_start == a.start and t.relation == 'mark'
            and t.part_of_speech == 'SCONJ' for t in tokens) for a in ancestors)
        enclosing_example = any(a.start in clause_hosts for a in ancestors)
        sibling_example = any(
            later.start > a.end and later.start in clause_hosts
            and later.head_start == a.head_start
            for a in ancestors if a.relation == 'advcl' for later in tokens)
        if nested_clause and not enclosing_example and not sibling_example:
            clauses.discard(ending)
    for start, ending in clause_hosts.items():
        if ending not in clauses:
            continue
        previous = max((end for end in clauses if end < start), default=0)
        for clause in tokens:
            if (clause.relation == 'advcl' and previous <= clause.start < start
                    and clause.head_start == by_start[start].head_start):
                for mark in tokens:
                    if (mark.head_start == clause.start and mark.relation == 'mark'
                            and mark.part_of_speech == 'SCONJ'):
                        end = mark.end
                        for punct in tokens:
                            if punct.start == end and punct.part_of_speech == 'PUNCT':
                                end = punct.end
                        internal.add(end)
    return frozenset(clauses), frozenset(nominals), frozenset(internal)


def dependency_boundary_score(tokens: tuple[DependencyToken, ...], offset: int) -> float:
    """Penalize cut dependencies, especially functional and attributive chains.

    Case/topic markers are evaluated through their governing phrase; their
    surface spelling never determines whether a boundary is preferred.
    """
    score = 0.0
    by_start = {t.start: t for t in tokens}
    for token in tokens:
        if token.start < offset < token.end:
            return -100.0
        crosses = ((token.end <= offset < token.head_end)
                   or (token.head_end <= offset < token.end))
        if crosses:
            head = by_start.get(token.head_start)
            attributive_chain = token.relation == 'advcl' and head and head.relation == 'acl'
            # A subject separated from its predicate tends to leave a hanging
            # clause. Penalize the dependency, not a particular particle;
            # this remains a score rather than an absolute prohibition.
            if token.relation in {'nsubj', 'csubj'}:
                score -= 7.0
            elif attributive_chain or token.relation in {
                'case', 'mark', 'aux', 'cop', 'compound', 'fixed', 'acl', 'nmod'
            }:
                score -= 5.0
            else:
                score -= 2.0
    # Include functional descendants (e.g. a fixed auxiliary attached to a
    # connective), but do not mistake a nominalized/attributive predicate for
    # an independent clause.
    for token in tokens:
        if token.part_of_speech not in {'VERB', 'ADJ', 'AUX', 'NOUN', 'ADV'} or token.end > offset:
            continue
        if token.relation not in {'ROOT', 'conj', 'parataxis', 'advcl', 'acl'}:
            continue
        head = by_start.get(token.head_start)
        dependents = [t for t in tokens if t.head_start == token.start and t.start != token.start
                      and t.relation not in {'conj', 'parataxis', 'advcl'}]
        enumeration = (any(t.relation == 'case' for t in dependents)
                       and any(t.part_of_speech == 'PART' and t.relation == 'mark'
                               for t in dependents))
        if token.relation == 'advcl' and head and head.relation == 'acl' and not enumeration:
            continue
        if token.relation == 'acl' and not any(t.part_of_speech == 'SCONJ' for t in dependents):
            continue
        if token.part_of_speech in {'ADJ', 'ADV', 'NOUN'} and not any(
                t.relation in {'mark', 'cop'} for t in dependents):
            continue
        if (any(t.relation == 'case' for t in dependents)
                and not any(t.part_of_speech == 'PART' and t.relation == 'mark'
                            for t in dependents)):
            continue
        closure = {token.start, *(t.start for t in dependents)}
        while True:
            extra = {t.start for t in tokens if t.head_start in closure
                     and t.relation in {'aux', 'cop', 'mark', 'fixed', 'punct'}}
            if extra <= closure:
                break
            closure |= extra
        end = max(t.end for t in tokens if t.start in closure)
        if token.relation == 'acl' and not any(
                t.end == end and t.part_of_speech == 'SCONJ' for t in tokens if t.start in closure):
            continue
        pending_head_argument = token.head_start > offset and any(
            t.head_start == token.head_start and t.start < token.start
            and t.relation in {'obj', 'obl', 'nsubj', 'csubj', 'dislocated'}
            for t in tokens
        )
        # A quoted complement still needs its following reporting predicate.
        # A PART marker is not a complete-clause reward; enumerated examples
        # have case dependents and retain their separate handling below.
        reported_complement = (
            token.relation == 'advcl' and head
            and head.part_of_speech == 'VERB' and head.start >= end
            and any(t.relation == 'mark' and t.part_of_speech == 'PART'
                    for t in dependents)
            and not any(t.relation == 'case' for t in dependents)
        )
        if end == offset and not pending_head_argument and not reported_complement:
            # An enumerated example inside a subordinate clause is weaker
            # than the eventual end of that complete clause.
            nested_enumeration = (enumeration and head and head.relation == 'advcl'
                                  and any(t.head_start == head.start and t.relation == 'mark'
                                          and t.part_of_speech == 'SCONJ' for t in tokens))
            score += 2.0 if nested_enumeration else 16.0 if enumeration else 6.0
    return score
