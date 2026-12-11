"""Word-aware subtitle builder adapter."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
import inspect
from pathlib import Path
import unicodedata

from jp_learning_platform.domain import LearningWord, Sentence, Subtitle, TimeRange
from jp_learning_platform.infrastructure.japanese_clause_links import (
    attached_clause_ending_offsets,
    embedded_question_offsets,
    necessary_predicate_link_offsets,
    paired_alternative_offsets,
)
from jp_learning_platform.infrastructure.analysis_environment import (
    ginza_environment_identity,
    sudachi_environment_identity,
)
from jp_learning_platform.infrastructure.pipeline_config import (
    DEFAULT_SUBTITLE_DISPLAY_CONFIG,
    SubtitleDisplayConfig,
)
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    JapaneseMorpheme,
    SudachiMorphologicalAnalyzer,
)
from jp_learning_platform.infrastructure.japanese_display_syntax import DependencyToken
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _question_label_before_scene
from jp_learning_platform.workflow.subtitle_builder_stage import (
    SubtitleBuild,
    SubtitleBuildRequest,
)

# Module-level functions reachable from build/_display_cues. Keep this explicit
# so unrelated/dead helpers do not invalidate output caches. Resolve names at
# fingerprint time rather than binding function objects once at module import.
_DISPLAY_HELPER_NAMES = (
    "_aligned_learning_units",
    "_past_adnominal_boundary_offsets",
    "_asr_boundary_offsets",
    "_complete_clause_boundary_indexes",
    "_complete_leading_response_boundary_indexes",
    "_display_boundary_priorities",
    "_display_offset",
    "_display_unit_end",
    "_has_embedded_subject_clause",
    "_has_embedded_topic_predicate",
    "_has_nominal_conditional_frame",
    "_modified_additive_argument_ends",
    "_has_reported_clause_without_other_cuts",
    "_independent_conjunction_spans",
    "_pad_brief_subtitles",
    "_response_display_time",
    "_trim_question_label_playback",
    "_retime_selected_cue_starts",
    "_source_gap_playback_start",
    "_safe_display_boundary_indexes",
    "_polar_question_modifier_spans",
    "_select_display_plan",
    "_short_main_clause_plan",
    "_temporal_modifier_spans",
    "_timed_boundaries",
)

_DISPLAY_LEADING_RESPONSE_UTTERANCES = frozenset((
    "はい", "ええ", "うん", "そうですね", "そうだね", "なるほど",
    "了解", "了解です", "わかりました", "分かりました",
    "ありがとうございます",
))


@dataclass(frozen=True, slots=True)
class WordSubtitleBuilder:
    """Build subtitle cues from segment sentences while preserving word timing."""

    config: SubtitleDisplayConfig = DEFAULT_SUBTITLE_DISPLAY_CONFIG
    analyzer: object | None = None
    syntax_analyzer: object | None = None
    display_revision: str = "strict-source-range-plan-v23"

    def cache_fingerprint_identity(self) -> str:
        """Declare output-affecting helpers beyond the runner's class hash."""
        from jp_learning_platform.infrastructure import japanese_display_syntax, short_response_timing

        uses_default_syntax = self.syntax_analyzer is None or isinstance(
            self.syntax_analyzer, japanese_display_syntax.GinzaDisplaySyntaxAnalyzer
        )
        syntax = ginza_environment_identity() if uses_default_syntax else "custom-syntax"
        dependencies = [globals()[name] for name in _DISPLAY_HELPER_NAMES]
        dependencies.extend((_question_label_before_scene, attached_clause_ending_offsets, embedded_question_offsets,
                             necessary_predicate_link_offsets, paired_alternative_offsets))
        dependencies.extend((
            # The independent-conjunction helper uses default Sudachi even
            # when the builder has a custom morphological analyzer.
            SudachiMorphologicalAnalyzer,
            japanese_display_syntax.dependency_boundary_score,
            japanese_display_syntax.enumeration_boundaries,
            short_response_timing.detect_short_response_end,
            short_response_timing.decode_audio_window,
            short_response_timing.quiet_tail_end,
        ))
        from jp_learning_platform.infrastructure import request_boundary_audio
        dependencies.extend((request_boundary_audio.request_pause,
                             request_boundary_audio.has_terminal_rise))
        if uses_default_syntax:
            dependencies.extend((japanese_display_syntax.GinzaDisplaySyntaxAnalyzer,
                                 japanese_display_syntax._pipeline))
        sources = '\n'.join(
            f'{dependency.__module__}.{dependency.__qualname__}\n{inspect.getsource(dependency)}'
            for dependency in dependencies
        )
        rules = sha256(sources.encode('utf-8')).hexdigest()
        return (f"{sudachi_environment_identity()}:{syntax}:display-dependencies-v1:"
                f"{_DISPLAY_LEADING_RESPONSE_UTTERANCES!r}:{rules}")

    def build(self, request: SubtitleBuildRequest) -> SubtitleBuild:
        if not isinstance(request, SubtitleBuildRequest):
            raise TypeError("request must be a SubtitleBuildRequest.")

        subtitles: list[Subtitle] = []
        source_sentence_index = 0
        for segment in request.segments:
            sentences = segment.sentences or (
                Sentence(
                    text=segment.text,
                    time_range=segment.time_range,
                    words=(),
                ),
            )
            for sentence in sentences:
                for text, time_range, start_char, end_char in self._display_cues(
                    sentence, request.source_path
                ):
                    subtitles.append(
                        Subtitle(
                            index=len(subtitles) + 1,
                            text=text,
                            time_range=time_range,
                            source_sentence_index=source_sentence_index,
                            start_char=start_char,
                            end_char=end_char,
                        )
                    )
                source_sentence_index += 1

        timed = _retime_selected_cue_starts(
            _pad_brief_subtitles(tuple(subtitles)), request.segments)
        return SubtitleBuild(
            source_path=request.source_path,
            subtitles=_trim_question_label_playback(timed, request.segments, request.source_path),
        )

    def _display_parts(
        self, sentence: Sentence, source_path: Path | None = None
    ) -> tuple[tuple[str, TimeRange], ...]:
        """Cut one sentence into ``(text, time_range)`` display parts.

        Kept for callers that do not need source ranges; see
        ``_display_cues`` for the same cut with character ranges.
        """
        return tuple(
            (text, time_range)
            for text, time_range, _, _ in self._display_cues(sentence, source_path)
        )

    def _display_cues(
        self, sentence: Sentence, source_path: Path | None = None
    ) -> tuple[tuple[str, TimeRange, int, int], ...]:
        """Cut one sentence into display cues.

        Each part is ``(text, time_range, start_char, end_char)`` where the
        character range addresses ``sentence.text``. The parts always tile the
        sentence: the first starts at 0, each starts where the previous ended,
        and the last ends at ``len(sentence.text)``.
        """
        display_time = _response_display_time(sentence, source_path)
        whole = (0, len(sentence.text))
        if (len(sentence.text) < 20 and len(sentence.text) <= self.config.max_chars
                and sentence.time_range.duration_seconds <= self.config.max_duration_seconds):
            return ((sentence.text, display_time, *whole),)

        boundaries = _timed_boundaries(sentence)
        if len(boundaries) < 3:
            return ((sentence.text, display_time, *whole),)

        analyzer = self.analyzer or SudachiMorphologicalAnalyzer()
        boundary_priorities = _display_boundary_priorities(
            sentence, boundaries, self.syntax_analyzer, self.config.max_chars
        )
        from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
        syntax_tokens = (self.syntax_analyzer or GinzaDisplaySyntaxAnalyzer()).analyze_dependencies(sentence.text)
        safe_boundary_indexes = _safe_display_boundary_indexes(
            sentence,
            boundaries,
            analyzer,
            syntax_tokens=syntax_tokens,
        )
        response_filler_indexes = _acoustically_supported_response_filler_indexes(
            sentence, boundaries, safe_boundary_indexes, source_path
        )
        # Let a well-supported short-sentence boundary compete with keeping the
        # whole sentence; exclude weak cuts that fragment a readable cue.
        if len(sentence.text) <= self.config.max_chars:
            minimum_priority = (24. if sentence.time_range.duration_seconds
                                <= self.config.max_duration_seconds else 4.)
            safe_boundary_indexes = tuple(i for i in safe_boundary_indexes
                                          if i in (0, len(boundaries) - 1)
                                          or i in response_filler_indexes
                                          or boundary_priorities.get(i, 0.) >= minimum_priority)

        # When a short embedded clause has no good internal cut, keeping a
        # moderately longer cue can be more readable than breaking its meaning.
        # This is bounded by both duration and a small length allowance.
        within_embedded_allowance = (
            len(sentence.text) <= self.config.max_chars + max(1, self.config.max_chars // 4)
            and sentence.time_range.duration_seconds <= self.config.max_duration_seconds
        )
        internal_scores = [boundary_priorities.get(i, 0.) for i in safe_boundary_indexes
                           if 0 < i < len(boundaries) - 1]
        preserve_embedded = False
        from jp_learning_platform.infrastructure.japanese_display_syntax import enumeration_boundaries
        example_ends, nominal_ends, _ = enumeration_boundaries(sentence.text, syntax_tokens)
        if within_embedded_allowance and internal_scores:
            from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
            syntax = self.syntax_analyzer or GinzaDisplaySyntaxAnalyzer()
            tokens = syntax.analyze_dependencies(sentence.text)
            preserve_embedded = (
                (max(internal_scores) <= 0 and _has_embedded_subject_clause(tokens))
                or _has_reported_clause_without_other_cuts(tokens, boundaries, safe_boundary_indexes,
                                                           boundary_priorities)
                or (sentence.is_question and max(internal_scores) <= 4
                    and _has_nominal_conditional_frame(tokens))
                or (nominal_ends and not example_ends and max(internal_scores) <= 0)
            )
        clause_plan = _short_main_clause_plan(sentence, boundaries, safe_boundary_indexes,
                                              self.config, self.syntax_analyzer)
        # Keep a bounded topic-and-predicate construction intact when its
        # safe cuts all sever dependencies and its duration remains suitable.
        bounded_without_supported_cut = bool(
            self.config.max_chars < len(sentence.text)
            <= self.config.max_chars + max(1, self.config.max_chars // 3)
            and sentence.time_range.duration_seconds <= self.config.max_duration_seconds
            and internal_scores and max(internal_scores) < 0
        )
        preserve_without_supported_cut = (
            bounded_without_supported_cut and _has_embedded_topic_predicate(syntax_tokens)
        )
        complete_clause_indexes = _complete_clause_boundary_indexes(syntax_tokens, boundaries)
        complete_response_indexes = _complete_leading_response_boundary_indexes(
            sentence, boundaries, safe_boundary_indexes
        )
        # An ASR edge is only a small tie-breaker when the dependency graph
        # independently supports this exact safe boundary. It cannot turn a
        # weak cut into a complete clause or override a protected whole/plan.
        from jp_learning_platform.infrastructure.japanese_display_syntax import dependency_boundary_score
        plan_priorities = dict(boundary_priorities)
        for index in response_filler_indexes:
            # Strong evidence makes this an attractive path, but the global
            # planner can still retain the sentence or select another cut.
            plan_priorities[index] = max(24., plan_priorities.get(index, 0.))
        asr_offsets = _asr_boundary_offsets(sentence)
        for index in safe_boundary_indexes:
            offset = boundaries[index][0]
            if (0 < index < len(boundaries) - 1 and offset in asr_offsets
                    and dependency_boundary_score(syntax_tokens, len(sentence.text[:offset].rstrip())) >= 6.):
                plan_priorities[index] = plan_priorities.get(index, 0.) + .5
        acoustically_supported_response_restart = bool(response_filler_indexes)
        plan = ((0, len(boundaries) - 1)
                if (preserve_embedded or preserve_without_supported_cut)
                and not acoustically_supported_response_restart
                else clause_plan or _select_display_plan(
            boundaries, plan_priorities, safe_boundary_indexes,
            self.config.max_chars, self.config.max_duration_seconds, complete_clause_indexes,
            complete_response_indexes,
        ))
        # Keep the bounded sentence together if its only chosen cut detaches
        # a modified additive argument and no supported clause cut remains.
        preserve_additive_argument = (
            len(plan) == 3 and not clause_plan and bounded_without_supported_cut
            and not complete_clause_indexes.intersection(safe_boundary_indexes)
            and boundaries[plan[1]][0] not in asr_offsets
            and boundaries[plan[1]][0] in _modified_additive_argument_ends(sentence.text, syntax_tokens)
        )
        if plan == (0, len(boundaries) - 1) or preserve_additive_argument:
            return ((sentence.text, display_time, *whole),)
        parts: list[tuple[str, TimeRange, int, int]] = []
        for start_boundary, end_index in zip(plan, plan[1:]):
            start_char, start_time = boundaries[start_boundary]
            end_char, end_time = boundaries[end_index]
            text = sentence.text[start_char:end_char]
            if end_index in complete_response_indexes and not text.rstrip().endswith(
                ("。", "！", "？", ".", "!", "?")
            ):
                text = text.rstrip() + "。"
            parts.append(
                (
                    text,
                    TimeRange(start_time, end_time),
                    start_char,
                    end_char,
                )
            )
        return tuple(parts)


def _has_embedded_topic_predicate(tokens):
    """Identify a topic attached to a predicate inside a nominal clause."""
    by_start = {token.start: token for token in tokens}
    for topic in tokens:
        if topic.relation != 'dislocated':
            continue
        predicate = by_start.get(topic.head_start)
        nominal = by_start.get(predicate.head_start) if predicate else None
        if (predicate and predicate.relation == 'acl' and nominal
                and nominal.relation in {'nsubj', 'csubj'}):
            return True
    return False


def _modified_additive_argument_ends(text: str, tokens: tuple[DependencyToken, ...]) -> set[int]:
    """Locate the end of relative-clause-modified arguments marked by も."""
    roots = {token.start for token in tokens
             if token.relation == "ROOT" and token.part_of_speech == "VERB"}
    modified = {token.head_start for token in tokens
                if token.relation == "acl" and token.end <= token.head_start}
    nominals = {token.start for token in tokens
                if token.part_of_speech in {"NOUN", "PROPN"}
                and token.relation in {"nsubj", "obj", "obl"}
                and token.start in modified and token.head_start in roots
                and token.end <= token.head_start}
    return {
        len(text) - len(text[token.end:].lstrip()) for token in tokens
        if token.relation == "case" and token.head_start in nominals
        and token.start >= token.head_end and text[token.start:token.end] == "も"
    }


def _complete_clause_boundary_indexes(tokens, boundaries):
    """Find marked subordinate clauses whose head is the main predicate."""
    roots = {t.start for t in tokens if t.relation == 'ROOT'}
    ends = {mark.end for clause in tokens
            if clause.relation == 'advcl' and clause.head_start in roots
            for mark in tokens if mark.head_start == clause.start
            and mark.relation == 'mark' and mark.part_of_speech == 'SCONJ'}
    # Display offsets retain a clause's trailing punctuation. Do not lose the
    # syntactic edge merely because the comma is attached to the left cue.
    for end in tuple(ends):
        cursor = end
        for token in sorted(tokens, key=lambda token: token.start):
            if token.start == cursor and token.part_of_speech == "PUNCT":
                cursor = token.end
        ends.add(cursor)
    return frozenset(i for i, (offset, _) in enumerate(boundaries) if offset in ends)


def _complete_leading_response_boundary_indexes(sentence, boundaries, safe_indexes):
    """Return safe cuts after a complete leading response expression.

    These cuts are eligible only when the display planner already has to plan
    the sentence. The set describes complete response utterances, not arbitrary
    occurrences of the same characters inside a clause.
    """
    result = set()
    for index in safe_indexes:
        if index <= 0 or index >= len(boundaries) - 1:
            continue
        offset = boundaries[index][0]
        prefix = "".join(sentence.text[:offset].split())
        if prefix in _DISPLAY_LEADING_RESPONSE_UTTERANCES:
            result.add(index)
    return frozenset(result)


def _acoustically_supported_response_filler_indexes(
    sentence, boundaries, safe_indexes, source_path
):
    """Find response-to-filler cuts backed by a pause and terminal pitch rise."""
    if source_path is None or not sentence.words:
        return frozenset()
    units = sentence.learning_words or _aligned_learning_units(sentence)
    if len(units) + 1 != len(boundaries):
        return frozenset()
    from jp_learning_platform.infrastructure.request_boundary_audio import (
        has_terminal_rise,
        request_pause,
    )

    launchers = ("えっと", "ええと", "あの", "それでは")
    supported = set()
    for index in safe_indexes:
        if index <= 0 or index >= len(units):
            continue
        offset = boundaries[index][0]
        prefix = "".join(sentence.text[:offset].split())
        following = "".join(sentence.text[offset:].split())
        if (prefix not in _DISPLAY_LEADING_RESPONSE_UTTERANCES
                or not following.startswith(launchers)):
            continue
        # Use the aligned response unit and next unit as the acoustic window;
        # the detector searches within it for a sustained quiet interval.
        quiet_start = request_pause(
            source_path,
            units[index - 1].time_range.start_seconds,
            units[index].time_range.start_seconds,
        )
        if quiet_start is not None and has_terminal_rise(source_path, quiet_start):
            supported.add(index)
    return frozenset(supported)


def _has_nominal_conditional_frame(tokens):
    """Recognize a nominal subordinate frame attached to the main predicate."""
    return any(t.relation == 'advcl' and t.part_of_speech == 'NOUN'
               and t.head_start > t.start
               and any(c.head_start == t.start and c.relation == 'cop' for c in tokens)
               for t in tokens)


def _has_reported_clause_without_other_cuts(tokens, boundaries, safe_indexes, priorities):
    """A quoted clause attached to a reporting predicate is not a free cut."""
    roots = {t.start for t in tokens if t.relation == 'ROOT' and t.part_of_speech == 'VERB'}
    quote_ends = {
        mark.end for clause in tokens
        if clause.relation == 'advcl' and clause.head_start in roots
        for mark in tokens
        if mark.head_start == clause.start and mark.relation == 'mark'
        and mark.part_of_speech == 'PART'
    }
    if not quote_ends:
        return False
    return all(priorities.get(i, 0.) <= 0 or boundaries[i][0] in quote_ends
               for i in safe_indexes if 0 < i < len(boundaries) - 1)


def _short_main_clause_plan(sentence, boundaries, safe_indexes, config, analyzer):
    """Keep a complete subordinate clause before a short main predicate."""
    from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
    tokens = (analyzer or GinzaDisplaySyntaxAnalyzer()).analyze_dependencies(sentence.text)
    limit = config.max_chars + max(1, config.max_chars // 4)
    for index in safe_indexes:
        if index in (0, len(boundaries) - 1):
            continue
        offset, time = boundaries[index]
        if not (len(sentence.text) > config.max_chars
                and config.max_chars * .75 <= offset <= limit
                and 0 < len(sentence.text) - offset <= 10):
            continue
        if (time - boundaries[0][1] > config.max_duration_seconds or
                boundaries[-1][1] - time > config.max_duration_seconds):
            continue
        roots = [t for t in tokens if t.relation == 'ROOT' and t.start >= offset]
        if not roots:
            continue
        root = roots[0]
        first = next((t for t in tokens if t.start == offset), None)
        if not first or not (first.start == root.start or
                              first.relation == 'advcl' and first.head_start == root.start):
            continue
        for clause in tokens:
            if clause.relation != 'advcl' or clause.head_start != root.start:
                continue
            marks = [t for t in tokens if t.head_start == clause.start
                     and t.relation == 'mark' and t.part_of_speech == 'SCONJ']
            end = max((t.end for t in marks), default=-1)
            for punct in tokens:
                if punct.start == end and punct.part_of_speech == 'PUNCT':
                    end = punct.end
            if end == offset:
                return (0, index, len(boundaries) - 1)
    return None


def _has_embedded_subject_clause(tokens) -> bool:
    """Recognize a marked subject–predicate clause modifying a nominal head."""
    by_start = {token.start: token for token in tokens}
    for token in tokens:
        head = by_start.get(token.head_start)
        if not (token.relation == 'acl' and token.part_of_speech in {'VERB', 'ADJ'}
                and head and head.part_of_speech in {'NOUN', 'PROPN'}):
            continue
        children = [child for child in tokens if child.head_start == token.start]
        if (any(child.relation in {'nsubj', 'csubj'} for child in children)
                and any(child.relation == 'mark' for child in children)):
            return True
        if head.relation in {'nsubj', 'csubj'} and any(
            child.relation == 'advcl'
            and any(argument.head_start == child.start and argument.relation == 'obj'
                    for argument in tokens)
            for child in children
        ):
            return True
    return False


def _select_display_plan(
    boundaries: tuple[tuple[int, float], ...],
    priorities: dict[int, float],
    safe_indexes: tuple[int, ...],
    max_chars: int,
    max_seconds: float,
    complete_clause_indexes: frozenset[int] = frozenset(),
    complete_response_indexes: frozenset[int] = frozenset(),
) -> tuple[int, ...]:
    """Compare complete paths, including the cost of every remaining cue.

    Costs are nonnegative so another cut must earn its place through improved
    syntax or readability. Duration stays constrained; a marked complete clause
    can modestly exceed the preferred length with an explicit cost. If no path
    fits, an indivisible lexical span can exceed either limit as a fallback.
    """
    def solve(indexes, allow_overflow=False):
        best = {0: (0., (0,))}
        for end in indexes[1:]:
            choices = []
            for start in indexes:
                if start >= end:
                    break
                if start not in best:
                    continue
                chars = boundaries[end][0] - boundaries[start][0]
                duration = boundaries[end][1] - boundaries[start][1]
                if chars <= 0 or duration <= 0:
                    continue
                char_overflow = max(0, chars - max_chars)
                duration_overflow = max(0., duration - max_seconds)
                bounded_clause = ((end in complete_clause_indexes
                                   or (start in complete_clause_indexes
                                       and end == len(boundaries) - 1))
                                  and not duration_overflow
                                  and chars <= max_chars + max(1, max_chars // 4))
                overflow = char_overflow + duration_overflow * 4
                if overflow and not allow_overflow and not bounded_clause:
                    continue
                # Short pieces are expensive even when they are the final cue.
                short_character_cost = (
                    0 if start == 0 and end in complete_response_indexes
                    else max(0, 10 - chars) * 2
                )
                short = max(0., .65 - duration) * 24 + short_character_cost
                boundary_cost = (10 - min(24., priorities.get(end, 0.))
                                 if end != len(boundaries) - 1 else 0.)
                cost, path = best[start]
                # Prefer balanced cues when dependency evidence is comparable;
                # stronger syntax evidence may still justify an uneven split.
                balance_cost = 12 * (chars / max_chars) ** 2
                choices.append((
                    cost + 10 + boundary_cost + short
                    + (char_overflow * .25 if bounded_clause else overflow * 100) + balance_cost,
                    path + (end,),
                ))
            if choices:
                best[end] = min(choices)
        return best.get(len(boundaries) - 1)

    indexes = tuple(sorted(set(safe_indexes) | {0, len(boundaries) - 1}))
    result = solve(indexes)
    if result is None:
        # Do not strand a functional morpheme merely to meet an impossible cap.
        result = solve(indexes, allow_overflow=True)
    if result is None:
        # Every cue needs a positive character span and duration. When neither
        # round finds a usable path (for example a zero-length sentence) there
        # is nothing to compare, so keep the original sentence whole, as the
        # short-sentence path already does.
        return (0, len(boundaries) - 1)
    return result[1]


def _timed_boundaries(sentence: Sentence) -> tuple[tuple[int, float], ...]:
    units = sentence.learning_words
    if not units:
        units = _aligned_learning_units(sentence)
    if not units:
        return ()

    if units[-1].end_char > sum(not character.isspace() for character in sentence.text):
        return ()
    boundaries: list[tuple[int, float]] = [
        (0, sentence.time_range.start_seconds)
    ]
    for index, unit in enumerate(units):
        if index + 1 < len(units):
            following = units[index + 1]
            time = (
                unit.time_range.end_seconds
                + following.time_range.start_seconds
            ) / 2
        else:
            time = sentence.time_range.end_seconds
        boundaries.append((_display_unit_end(sentence.text, unit.end_char), time))
    if boundaries[-1][0] != len(sentence.text):
        tail = sentence.text[boundaries[-1][0]:]
        if all(c.isspace() or unicodedata.category(c).startswith("P") for c in tail):
            boundaries[-1] = (len(sentence.text), sentence.time_range.end_seconds)
        else:
            return ()
    return tuple(boundaries)


def _raw_offsets(text: str) -> tuple[int, ...]:
    offsets = [0]
    for index, character in enumerate(text, start=1):
        if not character.isspace():
            offsets.append(index)
    if offsets[-1] != len(text):
        offsets[-1] = len(text)
    return tuple(offsets)


def _display_unit_end(text: str, compact_offset: int) -> int:
    """Keep omitted closing punctuation with its preceding lexical unit."""
    offset = _display_offset(text, compact_offset)
    while offset < len(text) and (text[offset].isspace()
            or unicodedata.category(text[offset]) in {"Pe", "Pf", "Po"}):
        offset += 1
    return offset


def _asr_boundary_offsets(sentence: Sentence) -> frozenset[int]:
    """Map ASR word boundaries to source offsets only when text matches exactly."""
    if not sentence.asr_boundary_word_indexes or not sentence.words:
        return frozenset()
    pieces = [''.join(word.text.split()) for word in sentence.words]
    if ''.join(pieces) != ''.join(sentence.text.split()):
        return frozenset()
    offsets = []
    total = 0
    for piece in pieces:
        total += len(piece)
        offsets.append(total)
    return frozenset(_display_unit_end(sentence.text, offsets[index - 1])
                     for index in sentence.asr_boundary_word_indexes
                     if 0 < index < len(pieces))


def _display_offset(text: str, compact_offset: int) -> int:
    """Map a no-whitespace character offset back into the original sentence."""
    if compact_offset <= 0:
        return 0
    seen = 0
    for index, character in enumerate(text):
        if character.isspace():
            continue
        seen += 1
        if seen == compact_offset:
            return index + 1
    return len(text)


def _aligned_learning_units(sentence: Sentence) -> tuple[LearningWord, ...]:
    units: list[LearningWord] = []
    cursor = 0
    for index, word in enumerate(sentence.words):
        text = word.text.replace(" ", "")
        if not text:
            continue
        end = cursor + len(text)
        units.append(
            LearningWord(
                text=text,
                start_char=cursor,
                end_char=end,
                aligned_word_indexes=(index,),
                time_range=word.time_range,
            )
        )
        cursor = end
    return tuple(units) if cursor == len(sentence.text) else ()


def _furthest_display_boundary(
    boundaries: tuple[tuple[int, float], ...],
    start_index: int,
    max_chars: int,
    max_duration_seconds: float,
    *,
    safe_boundary_indexes: tuple[int, ...] | None = None,
    boundary_priorities: dict[int, float] | None = None,
) -> int:
    start_char, start_time = boundaries[start_index]
    selected = start_index
    candidates = safe_boundary_indexes or tuple(range(len(boundaries)))
    for index in candidates:
        if index <= start_index:
            continue
        end_char, end_time = boundaries[index]
        if (
            end_char - start_char > max_chars
            or end_time - start_time > max_duration_seconds
        ):
            break
        selected = index
    if boundary_priorities and selected > start_index and selected != len(boundaries) - 1:
        # Avoid tiny leading cues: consider alternatives covering at least half
        # the text or time that the furthest fitting boundary would cover.
        furthest_char, furthest_time = boundaries[selected]
        alternatives = [index for index in candidates
                        if start_index < index <= selected and (
                            boundaries[index][0] - start_char >= (furthest_char - start_char) * .5
                            or boundaries[index][1] - start_time >= (furthest_time - start_time) * .5
                        )]
        # Avoid leaving a tiny final cue when an earlier lexical boundary can
        # preserve both pieces within the same character/duration constraints.
        balanced = [index for index in alternatives
                    if boundaries[-1][1] - boundaries[index][1] >= .65]
        if balanced:
            alternatives = balanced
        selected = max(alternatives, key=lambda index: (
            boundary_priorities.get(index, 0), index
        ))
    return selected


def _display_boundary_priorities(
    sentence: Sentence,
    boundaries: tuple[tuple[int, float], ...],
    analyzer: object | None,
    short_sentence_limit: int = DEFAULT_SUBTITLE_DISPLAY_CONFIG.max_chars,
) -> dict[int, float]:
    from jp_learning_platform.infrastructure.japanese_display_syntax import (
        GinzaDisplaySyntaxAnalyzer, dependency_boundary_score,
    )
    syntax = analyzer or GinzaDisplaySyntaxAnalyzer()
    tokens = syntax.analyze_dependencies(sentence.text)
    units = sentence.learning_words or _aligned_learning_units(sentence)
    priorities = {}
    for index, (offset, _) in enumerate(boundaries):
        score = dependency_boundary_score(tokens, len(sentence.text[:offset].rstrip()))
        if 0 < index < len(units):
            pause = max(0., units[index].time_range.start_seconds
                        - units[index - 1].time_range.end_seconds)
            score += min(pause, 2.)
        priorities[index] = score
    # Even a cue that fits the preferred length may contain two substantial
    # clauses. Compare both plans when the dependency graph supports a marked
    # clause followed by an independently parseable predicate.
    if len(sentence.text) <= short_sentence_limit:
        by_start = {t.start: t for t in tokens}
        for index, (offset, time) in enumerate(boundaries[1:-1], 1):
            if (offset < 10 or len(sentence.text) - offset < 10
                    or time - boundaries[0][1] < 1.5
                    or boundaries[-1][1] - time < 1.5):
                continue
            mark = next((t for t in tokens if t.end == offset and t.relation == 'mark'
                         and t.part_of_speech == 'SCONJ'), None)
            clause = by_start.get(mark.head_start) if mark else None
            governing = by_start.get(clause.head_start) if clause else None
            if not (clause and clause.relation == 'advcl' and governing
                    and governing.relation == 'advcl' and governing.start >= offset):
                continue
            if not (any(t.head_start == clause.start and t.relation == 'aux'
                        and t.end <= mark.start for t in tokens)
                    and any(child.head_start == clause.start and child.relation == 'advcl'
                            and any(t.head_start == child.start and t.relation == 'aux'
                                    for t in tokens) for child in tokens)):
                continue
            following = syntax.analyze_dependencies(sentence.text[offset:])
            if any(t.relation == 'ROOT' and t.part_of_speech in {'VERB', 'ADJ'} for t in following):
                priorities[index] = max(priorities[index], 24.)
    # A long parse may attach the subject of one clause to a later predicate.
    # Compare its prefix parse before rewarding a sequence of clause endings.
    repaired_clause_indexes = []
    for index, (offset, _) in enumerate(boundaries[1:-1], 1):
        prefix = sentence.text[:offset].rstrip()
        if len(prefix) < 10:
            continue
        full_end = next((t for t in tokens if t.end == len(prefix)), None)
        if not full_end or full_end.relation != 'aux':
            continue
        local = syntax.analyze_dependencies(prefix)
        root = next((t for t in local if t.relation == 'ROOT'), None)
        if (root and any(t.head_start == root.start and t.relation in {'nsubj', 'csubj'} for t in local)
                and any(t.end == len(prefix) and t.head_start == root.start
                        and t.relation == 'mark' and t.part_of_speech == 'SCONJ' for t in local)):
            repaired_clause_indexes.append(index)
    if repaired_clause_indexes:
        complete = _complete_clause_boundary_indexes(tokens, boundaries)
        for index in repaired_clause_indexes:
            if any(later > index for later in complete):
                priorities[index] = max(priorities[index], 24.)
                for later in complete:
                    if later > index:
                        priorities[later] = max(priorities[later], 24.)
    from jp_learning_platform.infrastructure.japanese_display_syntax import enumeration_boundaries
    example_ends, _, internal_ends = enumeration_boundaries(sentence.text, tokens)
    for index, (offset, _) in enumerate(boundaries):
        if offset in example_ends:
            priorities[index] = max(priorities[index], 24.)
        elif offset in internal_ends:
            priorities[index] -= 16.
    # Independent conjunctions introduce the following clause. Use their POS
    # from a second morphological view when the dependency parser absorbs one
    # into the preceding predicate's auxiliaries.
    for start, end in _independent_conjunction_spans(sentence.text):
        for index, (offset, _) in enumerate(boundaries):
            if offset == start or sentence.text[start:offset].isspace():
                priorities[index] = max(0., priorities.get(index, 0.)) + 6.
            elif start < offset <= end:
                priorities[index] = priorities.get(index, 0.) - 8.
    return priorities


@lru_cache(maxsize=256)
def _independent_conjunction_spans(text: str) -> tuple[tuple[int, int], ...]:
    """Check lexical POS in context and at supplied phrase onsets.

    A supplied space is only evidence for a second parse, never a forced cut.
    This recovers independent connectives misread as trailing auxiliaries.
    """
    analyzer = SudachiMorphologicalAnalyzer()
    spans = set()
    cursor = 0
    for morpheme in analyzer.analyze(text):
        start = _display_offset(text, cursor)
        cursor += sum(not c.isspace() for c in morpheme.surface)
        if morpheme.part_of_speech[:1] == ("接続詞",):
            spans.add((start, _display_offset(text, cursor)))
    for start in range(1, len(text)):
        if not text[start - 1].isspace() or text[start].isspace():
            continue
        morphemes = analyzer.analyze(text[start:])
        if morphemes and morphemes[0].part_of_speech[:1] == ("接続詞",):
            spans.add((start, start + len(morphemes[0].surface)))
    # At an explicitly supplied phrase onset, a fresh copula + connective
    # after a finite predicate is evidence of a new discourse phrase, even
    # when both parsers attach its morphology to the previous predicate.
    for start in range(1, len(text)):
        if not text[start - 1].isspace() or text[start].isspace():
            continue
        before = analyzer.analyze(text[:start])
        after = analyzer.analyze(text[start:])
        # A marked verbal/adjectival clause can also precede a discourse
        # restart. Require a copula on the right: a tense auxiliary after a
        # space can still complete the preceding predicate (e.g. て たから).
        predicate_ending = bool(before) and (
            "終止形" in before[-1].conjugation_form
            or (len(before) >= 2
                and before[-1].part_of_speech[:2] == ("助詞", "接続助詞")
                and before[-2].part_of_speech[:1] in {("動詞",), ("形容詞",), ("助動詞",)})
        )
        if (predicate_ending and len(after) >= 2
                and after[0].part_of_speech[:1] == ("助動詞",)
                and after[0].conjugation_type in {"助動詞-ダ", "助動詞-デス"}
                and after[1].part_of_speech[:2] == ("助詞", "接続助詞")):
            spans.add((start, start + len(after[0].surface) + len(after[1].surface)))
    return tuple(sorted(spans))


def _temporal_modifier_spans(
    text: str,
    morphemes: tuple[JapaneseMorpheme, ...],
    tokens: tuple[DependencyToken, ...],
) -> tuple[tuple[int, int], ...]:
    """Keep a case-marked adverbial nominal head with its attributive clause.

    Require agreement between morphology and dependencies, not a list of time
    nouns. Include the modifier's left arguments so a rejected verb/head cut
    cannot simply move backward and strand the modifier's case-marked object.
    """
    nominal_heads = set()
    cursor = 0
    for index, morpheme in enumerate(morphemes):
        start = _display_offset(text, cursor)
        while start < len(text) and text[start].isspace():
            start += 1
        cursor += sum(not char.isspace() for char in morpheme.surface)
        end = _display_offset(text, cursor)
        following = morphemes[index + 1] if index + 1 < len(morphemes) else None
        if (morpheme.part_of_speech[:3] == ("名詞", "普通名詞", "副詞可能")
                and following and following.part_of_speech[:2] == ("助詞", "格助詞")
                and text[start:end] == morpheme.surface):
            nominal_heads.add((start, end))
    spans = set()
    for head in tokens:
        if ((head.start, head.end) not in nominal_heads
                or head.part_of_speech not in {"NOUN", "ADV"}
                or head.relation not in {"obl", "advmod"}
                or not any(t.relation == "case" and t.head_start == head.start
                           and t.start >= head.end for t in tokens)):
            continue
        closure = {t.start for t in tokens if t.relation == "acl"
                   and t.head_start == head.start and t.end <= head.start
                   and t.part_of_speech in {"VERB", "ADJ"}}
        if not closure:
            continue
        while True:
            children = {t.start for t in tokens if t.head_start in closure
                        and t.end <= head.start
                        and t.relation not in {"conj", "parataxis", "discourse", "punct"}}
            if children <= closure:
                break
            closure |= children
        start = min(closure)
        if any(t.part_of_speech == "PUNCT" and start <= t.start < head.start for t in tokens):
            continue
        spans.add((start, head.start))
    return tuple(sorted(spans))


def _past_adnominal_boundary_offsets(text, morphemes, syntax_tokens):
    """Protect a past-tense modifier immediately before its parsed nominal head."""
    past_modifier_ends = set()
    cursor = 0
    for morpheme in morphemes:
        cursor += sum(not character.isspace() for character in morpheme.surface)
        if (morpheme.conjugation_type == "助動詞-タ"
                and "連体形" in morpheme.conjugation_form):
            past_modifier_ends.add(_display_unit_end(text, cursor))

    nominal_starts = {
        token.start for token in syntax_tokens if token.part_of_speech in {"NOUN", "PROPN"}
    }
    return {
        token.head_start for token in syntax_tokens
        if token.relation == "acl"
        and token.end <= token.head_start
        and token.head_start in past_modifier_ends & nominal_starts
    }


def _polar_question_modifier_spans(text, morphemes):
    """Keep a polar complement attached through intervening subject/adverbs."""
    words = [m for m in morphemes if m.surface.strip()]
    offsets = [0]
    for word in words:
        offsets.append(offsets[-1] + len(word.surface))
    if offsets[-1] != len("".join(text.split())):
        return ()
    spans = []
    for i in range(len(words) - 2):
        if [m.surface for m in words[i:i + 3]] != ["か", "どう", "か"]:
            continue
        if any(words[j].part_of_speech[0] != "助詞" for j in (i, i + 2)):
            continue
        for j in range(i + 3, min(i + 12, len(words))):
            word = words[j]
            pos = word.part_of_speech[0]
            if (word.normalized_form or word.dictionary_form) in {"確認", "分かる", "教える", "教わる"}:
                spans.append((_display_offset(text, offsets[i] + 1),
                              _display_offset(text, offsets[j])))
                break
            if not (pos in {"名詞", "代名詞", "副詞", "接尾辞"}
                    or word.part_of_speech[:2] == ("補助記号", "読点")
                    or (pos == "助詞" and word.surface in {"が", "は"})):
                break
    return tuple(spans)


def _safe_display_boundary_indexes(
    sentence: Sentence,
    boundaries: tuple[tuple[int, float], ...],
    analyzer: object,
    *,
    syntax_tokens: tuple[DependencyToken, ...] = (),
) -> tuple[int, ...]:
    """Exclude cuts that strand a functional or sentence-final morpheme."""
    units = sentence.learning_words or _aligned_learning_units(sentence)
    if not units or len(boundaries) != len(units) + 1:
        return tuple(range(len(boundaries)))

    try:
        morphemes = analyzer.analyze(sentence.text)
    except (AttributeError, LookupError):
        morphemes = ()
    temporal_edges = set()
    position = 0
    for index, item in enumerate(morphemes):
        position += len(item.surface)
        if item.part_of_speech[:3] == ("名詞", "普通名詞", "副詞可能"):
            following = morphemes[index + 1] if index + 1 < len(morphemes) else None
            if following and following.part_of_speech[:2] == ("助詞", "格助詞"):
                temporal_edges.add(_display_offset(sentence.text, position + len(following.surface)))
    unit_offsets = tuple(_display_unit_end(sentence.text, unit.end_char) for unit in units)
    functional_starts = set()
    cursor = 0
    for morpheme in morphemes:
        if morpheme.part_of_speech and morpheme.part_of_speech[0] in {"助詞", "助動詞", "補助記号"}:
            functional_starts.add(_display_offset(sentence.text, cursor))
        cursor += sum(not c.isspace() for c in morpheme.surface)

    conjunction_starts = {start for start, _ in _independent_conjunction_spans(sentence.text)}
    temporal_spans = _temporal_modifier_spans(sentence.text, morphemes, syntax_tokens)
    polar_spans = _polar_question_modifier_spans(sentence.text, morphemes)
    adnominal_edges = _past_adnominal_boundary_offsets(sentence.text, morphemes, syntax_tokens)
    attached_edges = {
        _display_unit_end(sentence.text, offset)
        for offset in attached_clause_ending_offsets(sentence.text)
    }
    attached_edges.update(
        offset + len(sentence.text[offset:]) - len(sentence.text[offset:].lstrip())
        for offset in (embedded_question_offsets(sentence.text, syntax_tokens, morphemes)
                       | necessary_predicate_link_offsets(
                           sentence.text, syntax_tokens, morphemes, protect_negative_continuation=True
                       ))
    )
    attached_edges.update(
        _display_unit_end(sentence.text, offset)
        for offset in paired_alternative_offsets(sentence.text, syntax_tokens)
    )
    safe = [0]
    for boundary_index in range(1, len(units)):
        left = units[boundary_index - 1]
        right = units[boundary_index]
        left_text = left.text.strip()
        right_text = right.text.strip()
        if not left_text or not right_text:
            continue
        char_position = unit_offsets[boundary_index - 1]
        if char_position in adnominal_edges or char_position in attached_edges:
            continue
        if any(start <= char_position <= end for start, end in polar_spans):
            continue
        if any(start < char_position <= end for start, end in temporal_spans):
            continue
        if ((char_position in functional_starts or char_position in temporal_edges)
                and not any(char_position == start or sentence.text[char_position:start].isspace()
                            for start in conjunction_starts if char_position <= start)):
            continue
        safe.append(boundary_index)
    safe.append(len(units))
    return tuple(safe)



__all__ = ["WordSubtitleBuilder"]


def _trim_question_label_playback(cues, segments, source_path):
    """Trim held silence on standalone exam labels before scene narration."""
    from jp_learning_platform.infrastructure.short_response_timing import detect_short_response_end

    sentences = [s for segment in segments for s in (segment.sentences or (None,))]
    analyzer = None
    result = list(cues)
    for i, (left, right) in enumerate(zip(cues, cues[1:])):
        index = left.source_sentence_index
        text = "".join(left.text.split())
        if (not text.endswith("番") or not text[:-1].isdecimal()
                or index is None or index >= len(sentences)
                or right.source_sentence_index != index + 1 or right.start_char != 0
                or abs(left.time_range.end_seconds - right.time_range.start_seconds) > 1e-6):
            continue
        sentence = sentences[index]
        following = sentences[index + 1] if index + 1 < len(sentences) else None
        if (sentence is None or not sentence.words or following is None
                or left.start_char != 0 or left.end_char != len(sentence.text)
                or sentence.words[-1].text != "番"):
            continue
        analyzer = analyzer or SudachiMorphologicalAnalyzer()
        scene = "".join(following.text.split())
        if not _question_label_before_scene(text, scene, analyzer.analyze(scene)):
            continue
        start = left.time_range.start_seconds
        original_end = left.time_range.end_seconds
        earliest = sentence.words[-1].time_range.start_seconds + .08
        end = detect_short_response_end(source_path, start, original_end, earliest_end=earliest)
        if end is not None and start < earliest <= end <= original_end - .4:
            result[i] = replace(left, time_range=TimeRange(start, round(end, 6)))
    return tuple(result)


def _response_display_time(sentence, source_path):
    text = "".join(sentence.text.split()).rstrip("。？！?!")
    responses = {"はい", "ええ", "うん", "そうだね", "そうですね", "なるほど",
                 "了解", "了解です", "わかりました", "分かりました", "ありがとうございます"}
    if (source_path is None or text not in responses or not sentence.words
            or sentence.time_range.duration_seconds < 3):
        return sentence.time_range
    lexical = [w for w in sentence.words if any(c.isalnum() for c in w.text)]
    if not lexical or lexical[-1].time_range.duration_seconds < 2:
        return sentence.time_range
    from jp_learning_platform.infrastructure.short_response_timing import detect_short_response_end
    end = detect_short_response_end(source_path, sentence.time_range.start_seconds,
                                    sentence.time_range.end_seconds,
                                    earliest_end=lexical[-1].time_range.start_seconds + .08)
    if end is None or end < lexical[-1].time_range.start_seconds:
        return sentence.time_range
    return TimeRange(sentence.time_range.start_seconds, end)


def _source_gap_playback_start(sentence, cue):
    """Project an already chosen cut into an explicitly aligned source gap.

    No planning inputs are changed. Require exact text correspondence and a
    source-token onset at the cut; ambiguous/interpolated boundaries stay put.
    """
    compact = "".join(c for c in sentence.text if not c.isspace())
    offset = sum(not c.isspace() for c in sentence.text[:cue.start_char])
    if offset <= 0 or not sentence.words or not sentence.learning_words:
        return cue.time_range.start_seconds
    source = []
    cursor = 0
    for word in sentence.words:
        text = "".join(c for c in word.text if not c.isspace())
        if text:
            source.append((cursor, text, word))
            cursor += len(text)
    if "".join(text for _, text, _ in source) != compact:
        return cue.time_range.start_seconds
    next_index = next((i for i, (start, _, _) in enumerate(source) if start == offset), None)
    unit_index = next((i for i, unit in enumerate(sentence.learning_words)
                       if unit.start_char == offset), None)
    if not next_index or not unit_index:
        return cue.time_range.start_seconds
    previous = source[next_index - 1][2].time_range.end_seconds
    following = source[next_index][2].time_range.start_seconds
    current = cue.time_range.start_seconds
    if not previous < following or current > previous:
        return current
    lexical_end = sentence.learning_words[unit_index - 1].time_range.end_seconds
    projected = (lexical_end + following) / 2
    return projected if previous <= projected <= following and current < projected else current


def _retime_selected_cue_starts(subtitles, segments, minimum_seconds=.65):
    """Playback-only projection after planning/padding; keep every cut and end."""
    sentences = [sentence for segment in segments for sentence in (segment.sentences or (None,))]
    result = []
    for cue in subtitles:
        index = cue.source_sentence_index
        if index is not None and 0 <= index < len(sentences) and sentences[index] is not None:
            start = _source_gap_playback_start(sentences[index], cue)
            if start > cue.time_range.start_seconds and cue.time_range.end_seconds - start >= minimum_seconds:
                cue = replace(cue, time_range=TimeRange(start, cue.time_range.end_seconds))
        result.append(cue)
    return tuple(result)


def _pad_brief_subtitles(subtitles, minimum_seconds=.65):
    """Use only the available gap after a brief cue, never the next speech cue."""
    result = []
    for index, subtitle in enumerate(subtitles):
        if (subtitle.time_range.duration_seconds >= minimum_seconds
                or index + 1 == len(subtitles)):
            result.append(subtitle); continue
        next_start = subtitles[index+1].time_range.start_seconds
        end = min(subtitle.time_range.start_seconds + minimum_seconds, next_start - .04)
        if end > subtitle.time_range.end_seconds:
            subtitle = replace(subtitle,time_range=TimeRange(subtitle.time_range.start_seconds,end))
        result.append(subtitle)
    return tuple(result)
