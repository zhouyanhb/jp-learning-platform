"""Optional, additive sentence boundaries after responses and before topic shifts."""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256
import inspect
import sys
import unicodedata

from jp_learning_platform.domain import Sentence, TimeRange
from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as base
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    JapaneseMorpheme,
    JapaneseMorphologicalAnalyzer,
)
from jp_learning_platform.workflow import (
    SentenceBoundaryDecision,
    SentenceBoundaryResolution,
    SentenceBoundaryResolutionRequest,
)

Analysis = tuple[JapaneseMorpheme, ...]


def _marked_response(tokens: Analysis) -> bool:
    if len(tokens) < 2 or tokens[-1].part_of_speech[:2] != ("助詞", "終助詞"):
        return False
    head = tokens[:-1]
    if head[0].part_of_speech[0] == "感動詞":
        head = head[1:]
    if not head or not head[-1].conjugation_form.startswith("終止形"):
        return False
    parts = tuple(t.part_of_speech[0] for t in head)
    return parts == ("形容詞",) or (
        parts == ("副詞", "助動詞")
        and head[-1].conjugation_type in {"助動詞-ダ", "助動詞-デス"}
    )


def _reason(left: Analysis, right: Analysis, asr_boundary: bool) -> str | None:
    if not right or not base._is_complete_clause(right):
        return None
    if not any(t.part_of_speech[0] in {"動詞", "形容詞"} for t in right):
        return None
    if any(t.surface in {"と", "って"} and t.part_of_speech[0] == "助詞" for t in right):
        return None

    first = right[0].part_of_speech[0]
    last = right[-1]
    marked = _marked_response(left)
    if first == "接続詞" and asr_boundary:
        if marked or (
            len(left) == 1
            and left[0].part_of_speech[0] == "感動詞"
            and base._is_short_response(left[0].surface, left)
        ):
            return "response_before_conjunction"
    if not marked:
        return None
    # An adjective and a final particle can form a label modifying the
    # following noun. A later volitional alone cannot resolve that ambiguity.
    if first == "名詞" and left[-2].part_of_speech[0] == "形容詞":
        return None
    if (
        first in {"副詞", "動詞", "代名詞", "名詞"}
        and last.conjugation_form.startswith("意志推量形")
        and (last.part_of_speech[0] == "動詞" or last.conjugation_type == "助動詞-マス")
    ):
        return "response_before_volitional"
    if (
        first == "感動詞"
        and last.conjugation_type in {"助動詞-マス", "助動詞-デス"}
        and last.conjugation_form.startswith("終止形")
    ):
        return "response_before_polite_reply"
    return None


def _has_modifier_frame(right: Analysis) -> bool:
    """Require a modifying phrase, a modified argument and its predicate."""
    if not right or right[0].part_of_speech[0] not in {"形容詞", "動詞"}:
        return False
    i = 1
    while i < len(right) and right[i].part_of_speech[0] == "助動詞":
        i += 1
    if (i + 2 >= len(right) or not right[i - 1].conjugation_form.startswith("連体形")
            or right[i].part_of_speech[0] != "名詞"
            or right[i + 1].part_of_speech[:2] != ("助詞", "格助詞")
            or right[i + 1].surface in {"と", "って"}):
        return False
    # Do not borrow evidence across a quote or comma. A quotation later
    # inside an already independent clause need not veto this boundary.
    argument = False
    for k in range(i + 2, len(right)):
        token = right[k]
        major = token.part_of_speech[0]
        if major == "補助記号" or (major == "助詞" and token.surface in {"と", "って"}):
            break
        if (k >= i + 4 and token.surface in {"が", "を"}
                and token.part_of_speech[:2] == ("助詞", "格助詞")
                and right[k - 2].conjugation_form.startswith("連体形")
                and right[k - 1].part_of_speech[0] == "名詞"):
            argument = True
        if argument and major in {"動詞", "形容詞"}:
            return True
    return False


def _is_proposal(tokens: Analysis) -> bool:
    return (
        len(tokens) in {3, 4} and tokens[0].part_of_speech[0] == "代名詞"
        and tokens[1].surface == "を" and tokens[1].part_of_speech[:2] == ("助詞", "格助詞")
        and tokens[2].part_of_speech[0] == "動詞"
        and tokens[-1].conjugation_form.startswith("意志推量形")
        and (len(tokens) == 3 or tokens[-1].conjugation_type == "助動詞-マス")
    )


def _context_reason(
    left: Analysis, right: Analysis, explicit_asr: bool, previous: Sentence | None,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> str | None:
    if not right or not base._is_complete_clause(right):
        return None
    # A bare copula is weak evidence. Require a preceding question and
    # a separate proposal with its own pronominal object.
    if (previous is not None and previous.is_question and len(left) == 2
            and left[0].part_of_speech[0] == "副詞"
            and left[1].conjugation_type in {"助動詞-ダ", "助動詞-デス"}
            and left[1].conjugation_form.startswith("終止形") and _is_proposal(right)):
        return "response_after_question_before_proposal"
    if not _marked_response(left) or not _has_modifier_frame(right):
        return None
    # A second interrogative can be part of a paired or embedded question.
    if any(t.surface == "か" and t.part_of_speech[0] == "助詞" for t in right):
        return None
    if explicit_asr and left[-2].part_of_speech[0] == "助動詞":
        return "response_before_asr_modifier"
    if (previous is not None and left[-2].part_of_speech[0] == "形容詞"
            and left[-1].surface == "ね"):
        prior = analyzer.analyze(base._compact_text(previous.text))
        if (len(prior) >= 2 and prior[-1].part_of_speech[:2] == ("助詞", "終助詞")
                and prior[-2].conjugation_form.startswith("意志推量形")
                and (prior[-2].part_of_speech[0] == "動詞"
                     or prior[-2].conjugation_type == "助動詞-マス")):
            return "response_after_invitation_before_modifier"
    return None


def _has_subject_and_verb(tokens: Analysis) -> bool:
    """Look for a nominative argument and its verb in the last clause."""
    verb = False
    for i in range(len(tokens) - 1, 0, -1):
        t = tokens[i]
        if t.part_of_speech[0] == "補助記号" or t.surface in {"って", "と", "か"}:
            break
        if t.part_of_speech[0] == "動詞":
            verb = True
        if (verb and t.surface == "が" and t.part_of_speech[:2] == ("助詞", "格助詞")
                and tokens[i - 1].part_of_speech[0] in {"名詞", "代名詞"}):
            return True
    return False


def _contrast_topic(right: Analysis) -> bool:
    # In running speech Sudachi may analyze the conjunction as two particles.
    if right[0].surface in {"でも", "しかし"} and right[0].part_of_speech[0] == "接続詞":
        topic = right[1:]
    elif (len(right) >= 2 and right[0].surface == "で" and right[1].surface == "も"
          and right[1].part_of_speech[:2] == ("助詞", "係助詞")):
        topic = right[2:]
    else:
        return False
    if (len(topic) < 3 or topic[0].part_of_speech[0] != "代名詞"
            or topic[1].surface != "は" or topic[1].part_of_speech[:2] != ("助詞", "係助詞")
            or not any(t.part_of_speech[0] in {"動詞", "形容詞"} for t in topic[2:])):
        return False
    if base._is_complete_clause(topic):
        return not any(t.surface in {"と", "って"} and t.part_of_speech[0] == "助詞"
                       for t in topic)
    # Spoken reports can trail off in the te-form after a complete thought.
    return (len(topic) >= 6 and topic[-1].part_of_speech[:2] == ("助詞", "接続助詞")
            and topic[-1].surface in {"て", "で"} and topic[-2].part_of_speech[0] == "動詞"
            and topic[-3].surface == "と" and base._is_complete_clause(topic[:-3]))


def _descriptive_topic(right: Analysis) -> bool:
    if (len(right) < 6 or right[0].part_of_speech[0] != "形容詞"
            or not right[0].conjugation_form.startswith("連体形")
            or right[1].part_of_speech[0] != "名詞"
            or right[2].surface != "って" or right[2].part_of_speech[:2] != ("助詞", "副助詞")):
        return False
    # Require a separate subject and a finite predicate after the topic.
    for i in range(4, len(right) - 1):
        if right[i].surface in {"って", "か", "、"}:
            return False
        if (right[i - 1].part_of_speech[0] == "名詞" and right[i].surface in {"が", "も"}
                and right[i].part_of_speech[0] == "助詞"):
            tail = right[i + 1:]
            return (tail[0].part_of_speech[0] in {"動詞", "形容詞"}
                    and tail[0].conjugation_form.startswith("終止形")
                    and all(t.part_of_speech[:2] == ("助詞", "終助詞") or t.surface == "し"
                            for t in tail[1:]))
    return False


def _restart_reason(
    tokens: Analysis, n: int, explicit_asr: bool, analyzer: JapaneseMorphologicalAnalyzer,
) -> str | None:
    end = tokens[n - 1]
    if (end.conjugation_type == "助動詞-タ" and end.conjugation_form.startswith("終止形")
            and tokens[n].surface in {"で", "でも", "しかし"}):
        if (_contrast_topic(tokens[n:]) and _has_subject_and_verb(tokens[:n])
                and not any(t.surface == "、" for t in tokens)):
            return "past_clause_before_contrast_topic"
    if (not explicit_asr or end.surface != "の" or n < 2
            or end.part_of_speech[:2] not in {("助詞", "格助詞"), ("助詞", "終助詞")}
            or tokens[n - 2].part_of_speech[0] != "動詞"
            or not tokens[n - 2].conjugation_form.startswith("終止形")
            or not _descriptive_topic(tokens[n:]) or not _has_subject_and_verb(tokens[:n])):
        return None
    # The joint parse may assign case to a sentence-final particle.
    # Do not override an attributive verb or a nominalizing particle.
    prefix = "".join(t.surface for t in tokens[:n])
    left = analyzer.analyze(prefix)
    if (left and "".join(t.surface for t in left) == prefix
            and left[-1].surface == end.surface
            and left[-1].part_of_speech[:2] == ("助詞", "終助詞")):
        return "explanation_before_asr_topic"
    return None


def _candidate(
    sentence: Sentence, analyzer: JapaneseMorphologicalAnalyzer, previous: Sentence | None = None,
) -> tuple[int, int, str] | None:
    words = sentence.words
    if (
        len(words) < 2 or sentence.learning_words or sentence.anomaly_kinds
        or sentence.excluded_from_language_evaluation or sentence.learning_words_suppressed
        or sentence.time_range.start_seconds != words[0].time_range.start_seconds
        or sentence.time_range.end_seconds != words[-1].time_range.end_seconds
    ):
        return None
    text = base._compact_text(sentence.text)
    # A comma can occur inside a clause. Never cut on punctuation alone.
    if not text or any(c != "、" and unicodedata.category(c).startswith("P") for c in text):
        return None
    if previous is not None and (
        previous.anomaly_kinds or previous.excluded_from_language_evaluation
        or not previous.words or previous.learning_words_suppressed
        or not 0 <= sentence.time_range.start_seconds - previous.time_range.end_seconds
        <= base.DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
    ):
        previous = None
    surfaces = [base._compact_text(w.text) for w in words]
    if not all(surfaces) or "".join(surfaces) != text:
        return None
    if any(w.time_range.duration_seconds <= 0 for w in words) or any(
        a.time_range.end_seconds > b.time_range.start_seconds
        for a, b in zip(words, words[1:])
    ):
        return None
    tokens = analyzer.analyze(text)
    if (
        "".join(t.surface for t in tokens) != text
        or any(not t.surface or not t.part_of_speech for t in tokens)
    ):
        return None

    aligned = {}
    offset = 0
    for index, surface in enumerate(surfaces[:-1], 1):
        offset += len(surface)
        aligned[offset] = index
    asr = base._asr_boundary_word_indexes(sentence)
    offset = 0
    candidates = []
    # Optional interjection, response head (one or two tokens), final particle.
    for n, token in enumerate(tokens[:4], 1):
        offset += len(token.surface)
        index = aligned.get(offset)
        if index is None:
            continue
        reason = None if "、" in text else _reason(tokens[:n], tokens[n:], index in asr)
        if not reason:
            reason = _context_reason(
                tokens[:n], tokens[n:], index in sentence.asr_boundary_word_indexes,
                previous, analyzer,
            )
        if reason:
            # Preserve the polar question construction even if the analyzer
            # labels its first particle as sentence-final.
            if text.startswith("かどうか", offset - 1):
                return None
            candidates.append((index, offset, reason))
    # Preserve existing response decisions. Only inspect longer clauses
    # when there was no response candidate at all.
    if not candidates and any(marker in text for marker in ("でも", "しかし", "って")):
        offset = 0
        for n, token in enumerate(tokens[:-1], 1):
            offset += len(token.surface)
            index = aligned.get(offset)
            if index is None:
                continue
            reason = _restart_reason(tokens, n, index in sentence.asr_boundary_word_indexes, analyzer)
            if reason:
                candidates.append((index, offset, reason))
    if len(candidates) != 1:
        return None
    index, offset, reason = candidates[0]
    # Slice the original string, never the NFKC representation. A normalization
    # expansion or a combining mark must not move a cut into a character.
    for end in range(1, len(sentence.text)):
        prefix = base._compact_text(sentence.text[:end])
        if len(prefix) > offset:
            return None
        if prefix == text[:offset] and base._compact_text(sentence.text[end:]) == text[offset:]:
            return index, end, reason
    return None


def _children(sentence: Sentence, index: int, end: int) -> tuple[Sentence, Sentence]:
    def child(start: int, stop: int, text: str) -> Sentence:
        words = sentence.words[start:stop]
        return replace(
            sentence, text=text, words=words, is_question=False,
            time_range=TimeRange(words[0].time_range.start_seconds, words[-1].time_range.end_seconds),
            asr_boundary_word_indexes=base._slice_asr_boundaries(
                sentence.asr_boundary_word_indexes, start, stop
            ),
        )

    return child(0, index, sentence.text[:end]), child(index, len(sentence.words), sentence.text[end:])


def _refine(
    original: SentenceBoundaryResolution, analyzer: JapaneseMorphologicalAnalyzer
) -> SentenceBoundaryResolution:
    # Work on the final sentence spans. Never rebuild segment text, re-run
    # numbering, or alter an existing neighbor's question classification.
    segments = []
    decisions = []
    following = None
    for pos in reversed(range(len(original.segments))):
        group = original.segments[pos]
        sentences = []
        for number in reversed(range(len(group.sentences))):
            sentence = group.sentences[number]
            previous = None
            if number:
                previous = group.sentences[number - 1]
            elif pos and original.segments[pos - 1].sentences:
                previous = original.segments[pos - 1].sentences[-1]
            candidate = _candidate(sentence, analyzer, previous)
            if candidate is None:
                sentences.append(sentence)
                following = sentence
                continue
            index, end, reason = candidate
            left, right = _children(sentence, index, end)
            right = replace(right, is_question=base._classify_sentence_question(right, analyzer, following))
            left = replace(left, is_question=base._classify_sentence_question(left, analyzer, right))
            sentences.extend((right, left))
            following = left
            decisions.append(SentenceBoundaryDecision(
                segment_position=group.position, sentence_index=number, word_index=index - 1,
                gap_seconds=right.time_range.start_seconds - left.time_range.end_seconds,
                reason=reason, left_text=left.text, right_text=right.text,
            ))
        if len(sentences) != len(group.sentences):
            group = replace(group, sentences=tuple(reversed(sentences)))
        segments.append(group)
    if not decisions:
        return original
    return replace(original, segments=tuple(reversed(segments)),
                   decisions=original.decisions + tuple(reversed(decisions)))


class ResponseBoundaryResolver(base.JapaneseSentenceBoundaryResolver):
    """Opt-in stage 05 refinement. Retain the original resolver's default cache key."""

    __slots__ = ()

    def cache_fingerprint_identity(self) -> str:
        source = inspect.getsource(base) + inspect.getsource(sys.modules[__name__])
        return super().cache_fingerprint_identity() + ":response:" + sha256(source.encode()).hexdigest()

    def resolve(self, request: SentenceBoundaryResolutionRequest) -> SentenceBoundaryResolution:
        result = super().resolve(request)
        if self.morphological_analyzer is None:
            return result
        return _refine(result, self.morphological_analyzer)
