"""Pause-aware Japanese sentence boundary resolver."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import re
import unicodedata
from collections.abc import Callable

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.japanese_clause_links import (
    attached_clause_ending_offsets,
    embedded_question_offsets,
    necessary_predicate_link_offsets,
    paired_alternative_offsets,
)
from jp_learning_platform.infrastructure.analysis_environment import (
    ginza_environment_identity,
)
from jp_learning_platform.infrastructure.pipeline_config import (
    DEFAULT_SENTENCE_BOUNDARY_CONFIG,
)
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    JapaneseMorpheme,
    JapaneseMorphologicalAnalyzer,
)
from jp_learning_platform.infrastructure.request_boundary_audio import (
    has_terminal_rise,
    request_pause,
)
from jp_learning_platform.infrastructure.reference_speaker_handoff import (
    normalize_reference_text,
    reference_handoff_anchors,
)
from jp_learning_platform.workflow.sentence_boundary_stage import (
    CrossSegmentMergeDecision,
    CrossSegmentMergeEvidence,
    SentenceBoundaryDecision,
    SentenceBoundaryResolution,
    SentenceBoundaryResolutionRequest,
    SpeakerTurnCandidate,
)

DEFAULT_SENTENCE_BOUNDARY_MIN_PAUSE_SECONDS = (
    DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds
)
DEFAULT_SENTENCE_BOUNDARY_TERMINAL_MARKS = (
    DEFAULT_SENTENCE_BOUNDARY_CONFIG.terminal_marks
)
DEFAULT_SENTENCE_BOUNDARY_FINAL_SUFFIXES = (
    DEFAULT_SENTENCE_BOUNDARY_CONFIG.sentence_final_suffixes
)

_CLOSING_QUOTES = frozenset(("」", "』", "）", ")", "】", "］", "]", "〉", "》"))
_STRONG_PAUSE_SECONDS = 1.5
_SENTENCE_FINAL_PARTICLES = frozenset(("か", "ね", "よ", "な"))
_INDEPENDENT_DISCOURSE_STARTS = (
    "でも",
    "しかし",
    "けれども",
    "ところで",
)
_RESPONSE_STARTS = (
    "はい",
    "うん",
    "そうですか",
    "そうですね",
    "なるほど",
    "ごめんなさい",
    "すみません",
)
_SHORT_RESPONSE_UTTERANCES = frozenset(_RESPONSE_STARTS)
_ELLIPTICAL_TURN_ENDS = ("て", "で", "し", "から", "けど", "が", "ので")


@dataclass(frozen=True, slots=True)
class JapaneseSentenceBoundaryResolver:
    """Split sentence-sized ASR segments using punctuation and word-level pauses."""

    min_pause_seconds: float = DEFAULT_SENTENCE_BOUNDARY_MIN_PAUSE_SECONDS
    terminal_marks: tuple[str, ...] = DEFAULT_SENTENCE_BOUNDARY_TERMINAL_MARKS
    sentence_final_suffixes: tuple[str, ...] = DEFAULT_SENTENCE_BOUNDARY_FINAL_SUFFIXES
    morphological_analyzer: JapaneseMorphologicalAnalyzer | None = None
    rule_revision: str = "contextual-clause-reconstruction-v40"
    speaker_reference_text: str | None = None
    acoustic_merge_veto: Callable[
        [SentenceBoundaryResolutionRequest, tuple[CrossSegmentMergeDecision, ...]],
        frozenset[tuple[float, float]],
    ] | None = None

    def cache_fingerprint_identity(self) -> str:
        """Cross-segment merge decisions parse dependencies with GiNZA.

        The parser is created inside module-level helpers, so its version is
        invisible to the stage fingerprint unless it is declared here. The
        Sudachi analyzer, when configured, is a visible field and reports its
        own identity.
        """
        import hashlib
        import inspect
        from importlib.metadata import PackageNotFoundError, version
        from shutil import which

        from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window

        restart_digest = hashlib.sha256(
            inspect.getsource(_paused_conjunctive_discourse_restart).encode('utf-8')
        ).hexdigest()
        closed_restart_digest = hashlib.sha256("".join(
            inspect.getsource(helper) for helper in
            (_closed_clause_restart, _distinct_root_parse,
             _minimal_dependent_prefix_length, _prefix_cuts_lexical_dependency,
             _ambiguous_number_host, _split_confirmed_embedded_numbering,
             _resolve_cross_segment_numbering_bodies, _leading_structural_number_and_body,
             _remove_duplicate_question_label_tails,
             _remove_duplicate_option_label_heads,
             _restore_detached_question_labels, _question_label_audio_range,
             _has_matrix_interrogative, _classify_sentence_question,
             _paused_topic_question_restart, _question_label_before_scene,
             _restore_acoustic_veto_edges, _resolve_exam_numbering,
             _join_exam_label_fragments, _exam_heading, _split_exam_heading,
             _resolve_exam_options, _parse_exam_options, _mark_exam_option,
             _restore_exam_scene_labels, _is_exam_scene, _exam_marker_before,
             _reattach_unaligned_compound_prefixes)
        ).encode('utf-8')).hexdigest()
        detached_topic_digest = hashlib.sha256(
            (inspect.getsource(_detached_comparative_topic)
             + inspect.getsource(_trailing_reaction_boundary)).encode('utf-8')
        ).hexdigest()
        cross_segment_question_digest = hashlib.sha256("".join(
            inspect.getsource(helper) for helper in
            (_merge_high_confidence_cross_segment_continuations,
             _cross_segment_merge_score,
             _is_temporal_question_continuation,
             _is_temporal_action_question_frame)
        ).encode('utf-8')).hexdigest()
        fixed_auxiliary_digest = hashlib.sha256(
            inspect.getsource(_crosses_fixed_auxiliary_chain).encode('utf-8')
        ).hexdigest()
        clause_links_digest = hashlib.sha256(
            (inspect.getsource(attached_clause_ending_offsets)
             + inspect.getsource(embedded_question_offsets)
             + inspect.getsource(paired_alternative_offsets)
             + inspect.getsource(necessary_predicate_link_offsets)).encode('utf-8')
        ).hexdigest()
        acoustic_digest = hashlib.sha256("".join(
            inspect.getsource(helper)
            for helper in (_split_acoustic_requests, _has_schedule_after_group_request,
                           request_pause, has_terminal_rise, decode_audio_window,
                           _split_reference_handoffs, reference_handoff_anchors, normalize_reference_text)
        ).encode("utf-8")).hexdigest()
        try:
            pitch_version = version("librosa")
        except PackageNotFoundError:
            pitch_version = "missing"
        return (f'{ginza_environment_identity()}:paused-restart:{restart_digest}'
                f':fixed-auxiliary:{fixed_auxiliary_digest}:clause-links:{clause_links_digest}'
                f':closed-restart:{closed_restart_digest}'
                f':detached-topic:{detached_topic_digest}'
                f':cross-segment-question:{cross_segment_question_digest}'
                f':acoustic-request:{acoustic_digest}:{pitch_version}:{which("ffmpeg")}')

    def resolve(
        self,
        request: SentenceBoundaryResolutionRequest,
    ) -> SentenceBoundaryResolution:
        if not isinstance(request, SentenceBoundaryResolutionRequest):
            raise TypeError("request must be a SentenceBoundaryResolutionRequest.")

        segments = _reattach_syntactic_prefixes(
            request.segments,
            self.morphological_analyzer,
        )
        segments, early_cross_segment_merges = (
            _merge_high_confidence_cross_segment_continuations(
                segments,
                self.morphological_analyzer,
                max_fragment_gap_seconds=(
                    DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
                ),
            )
        )
        segments = _merge_adjacent_dependent_continuations(
            segments,
            self.morphological_analyzer,
        )
        segments = _merge_adjacent_connective_continuations(
            segments,
            self.morphological_analyzer,
        )
        resolved_segments: list[Segment] = []
        decisions: list[SentenceBoundaryDecision] = []
        speaker_turn_candidates: list[SpeakerTurnCandidate] = []
        internal_cross_segment_merges: list[CrossSegmentMergeDecision] = []
        for segment in segments:
            (
                resolved_segment,
                segment_decisions,
                segment_turn_candidates,
                segment_cross_merges,
            ) = self._resolve_segment(segment)
            resolved_segments.append(resolved_segment)
            decisions.extend(segment_decisions)
            speaker_turn_candidates.extend(segment_turn_candidates)
            internal_cross_segment_merges.extend(segment_cross_merges)

        # Re-evaluate within the shorter clauses produced by the first pass:
        # a later unrelated clause can change the dependency parse of an
        # earlier question in the original ASR segment.
        second_pass = []
        for segment in resolved_segments:
            updated, new_decisions, new_turns, new_merges = self._resolve_segment(segment)
            second_pass.append(updated)
            decisions.extend(new_decisions)
            speaker_turn_candidates.extend(t for t in new_turns if t not in speaker_turn_candidates)
            internal_cross_segment_merges.extend(new_merges)
        resolved_segments = second_pass

        resolved_segments, late_cross_segment_merges = (
            _merge_high_confidence_cross_segment_continuations(
                tuple(resolved_segments),
                self.morphological_analyzer,
            )
        )
        resolved_segments, adjacent_sentence_merges = (
            _merge_high_confidence_adjacent_sentences(
                resolved_segments,
                self.morphological_analyzer,
            )
        )
        cross_segment_merges = _deduplicate_cross_segment_merges(
            (
                *early_cross_segment_merges,
                *internal_cross_segment_merges,
                *late_cross_segment_merges,
                *adjacent_sentence_merges,
            )
        )

        resolved_segments, cross_segment_decisions = (
            _resolve_cross_segment_numbering_bodies(
                tuple(resolved_segments),
                self.morphological_analyzer,
                source_path=request.source_path,
            )
        )
        decisions.extend(cross_segment_decisions)

        if self.morphological_analyzer is not None:
            resolved_segments = _split_short_response_turns(
                resolved_segments, self.morphological_analyzer
            )
            resolved_segments, discourse_decisions = _split_discourse_restarts(
                resolved_segments, self.morphological_analyzer
            )
            decisions.extend(discourse_decisions)
            has_audio = request.source_path.is_file()
            if has_audio or self.speaker_reference_text is not None:
                original_edges = {
                    (sentence.words[index - 1], sentence.words[index])
                    for segment in request.segments for sentence in segment.sentences
                    for index in _asr_boundary_word_indexes(sentence)
                }
            if has_audio:
                resolved_segments, acoustic_decisions = _split_acoustic_requests(
                    resolved_segments, self.morphological_analyzer, request.source_path,
                    original_edges, request.segments,
                )
                decisions.extend(acoustic_decisions)
            if self.speaker_reference_text is not None:
                original_sentences = [s for g in request.segments for s in g.sentences if s.words]
                original_edges.update(
                    (left.words[-1], right.words[0])
                    for left, right in zip(original_sentences, original_sentences[1:])
                )
                resolved_segments, reference_decisions = _split_reference_handoffs(
                    resolved_segments, request.segments, original_edges,
                    reference_handoff_anchors(self.speaker_reference_text),
                    self.morphological_analyzer,
                )
                decisions.extend(reference_decisions)
            if has_audio and self.acoustic_merge_veto is not None and cross_segment_merges:
                remaining_edges = {
                    (sentence.words[i - 1].time_range.end_seconds,
                     sentence.words[i].time_range.start_seconds)
                    for segment in resolved_segments
                    for sentence in segment.sentences
                    for i in _asr_boundary_word_indexes(sentence)
                }
                remaining_merges = tuple(
                    merge for merge in cross_segment_merges
                    if (merge.left_end_seconds, merge.right_start_seconds) in remaining_edges
                )
                accepted = (
                    self.acoustic_merge_veto(request, remaining_merges)
                    if remaining_merges else frozenset()
                )
                resolved_segments, acoustic_veto_decisions = _restore_acoustic_veto_edges(
                    resolved_segments, request.segments, cross_segment_merges, accepted,
                )
                decisions.extend(acoustic_veto_decisions)
            resolved_segments, prefix_decisions = _reattach_unaligned_compound_prefixes(
                resolved_segments, self.morphological_analyzer,
            )
            decisions.extend(prefix_decisions)
            flattened = [s for seg in resolved_segments for s in seg.sentences]
            following = {id(s): flattened[i+1] if i+1 < len(flattened) else None
                         for i, s in enumerate(flattened)}
            resolved_segments = tuple(
                replace(segment, sentences=tuple(
                    replace(sentence, is_question=_classify_sentence_question(
                        sentence, self.morphological_analyzer, following[id(sentence)]
                    )) for sentence in segment.sentences
                )) for segment in resolved_segments
            )

        source_text = _compact_text("".join(segment.text for segment in request.segments))
        resolved_text = _compact_text("".join(segment.text for segment in resolved_segments))
        # Only explicitly audited duplicate labels may be removed. Match the
        # full original sentence uniquely; every other character stays subject
        # to the existing preservation and order check.
        for decision in cross_segment_decisions:
            if decision.reason == "duplicate_next_question_label_tail":
                original = _compact_text(decision.left_text)
                if source_text.count(original) != 1 or not original[-1:].isdecimal():
                    raise ValueError("Duplicate question label is not uniquely located.")
                source_text = source_text.replace(original, original[:-1], 1)
            elif decision.reason == "duplicate_option_label_head":
                prefix = _compact_text(decision.left_text)
                retained = _compact_text(decision.right_text)
                original = prefix + retained
                if len(prefix) != 1 or not prefix.isdecimal() or source_text.count(original) != 1:
                    raise ValueError("Duplicate option label is not uniquely located.")
                source_text = source_text.replace(original, retained, 1)
        if not _is_ordered_subsequence(source_text, resolved_text):
            raise ValueError(
                "Sentence boundary resolution must not delete or reorder source text."
            )

        if self.morphological_analyzer is not None:
            resolved_segments, exam_decisions = _resolve_exam_numbering(
                resolved_segments, request.source_path, self.morphological_analyzer,
            )
            decisions.extend(exam_decisions)
        return SentenceBoundaryResolution(
            source_path=request.source_path,
            segments=tuple(resolved_segments),
            decisions=tuple(decisions),
            speaker_turn_candidates=tuple(speaker_turn_candidates),
            cross_segment_merges=cross_segment_merges,
        )

    def _resolve_segment(
        self,
        segment: Segment,
    ) -> tuple[
        Segment,
        tuple[SentenceBoundaryDecision, ...],
        tuple[SpeakerTurnCandidate, ...],
        tuple[CrossSegmentMergeDecision, ...],
    ]:
        sentences = segment.sentences or (
            Sentence(
                text=segment.text,
                time_range=segment.time_range,
                words=(),
            ),
        )

        resolved_sentences: list[Sentence] = []
        decisions: list[SentenceBoundaryDecision] = []
        speaker_turn_candidates: list[SpeakerTurnCandidate] = []
        cross_segment_merges: list[CrossSegmentMergeDecision] = []
        for sentence_index, sentence in enumerate(sentences):
            (
                sentence_parts,
                sentence_decisions,
                sentence_turn_candidates,
                sentence_cross_merges,
            ) = self._split_sentence(segment.position, sentence_index, sentence)
            resolved_sentences.extend(sentence_parts)
            decisions.extend(sentence_decisions)
            speaker_turn_candidates.extend(sentence_turn_candidates)
            cross_segment_merges.extend(sentence_cross_merges)

        if tuple(resolved_sentences) == sentences:
            return (
                segment,
                tuple(decisions),
                tuple(speaker_turn_candidates),
                tuple(cross_segment_merges),
            )

        return (
            Segment(
                position=segment.position,
                text="".join(sentence.text for sentence in resolved_sentences),
                time_range=segment.time_range,
                sentences=tuple(resolved_sentences),
            ),
            tuple(decisions),
            tuple(speaker_turn_candidates),
            tuple(cross_segment_merges),
        )

    def _split_sentence(
        self,
        segment_position: int,
        sentence_index: int,
        sentence: Sentence,
    ) -> tuple[
        tuple[Sentence, ...],
        tuple[SentenceBoundaryDecision, ...],
        tuple[SpeakerTurnCandidate, ...],
        tuple[CrossSegmentMergeDecision, ...],
    ]:
        if len(sentence.words) < 2:
            return (sentence,), (), (), ()

        boundaries: list[int] = []
        asr_boundaries = _asr_boundary_word_indexes(sentence)
        structured_numbering_starts = _structured_numbering_start_indexes(
            sentence.words,
            self.morphological_analyzer,
            asr_boundaries,
        )
        decisions: list[SentenceBoundaryDecision] = []
        speaker_turn_candidates: list[SpeakerTurnCandidate] = []
        cross_segment_merges: list[CrossSegmentMergeDecision] = []
        chunk_start = 0
        for word_index in range(len(sentence.words) - 1):
            turn_reason = _speaker_turn_candidate_reason(
                sentence.words,
                chunk_start,
                word_index,
                word_index + 1 in asr_boundaries,
                self.morphological_analyzer,
            )
            cross_merge = self._internal_asr_merge_decision(
                segment_position,
                sentence,
                chunk_start,
                word_index,
                word_index + 1 in asr_boundaries,
            )
            if cross_merge is not None:
                reason = None
                cross_segment_merges.append(cross_merge)
            elif word_index + 1 in structured_numbering_starts:
                reason = "structured_numbering_sequence"
            else:
                reason = self._boundary_reason(
                    sentence.words,
                    chunk_start,
                    word_index,
                    word_index + 1 in asr_boundaries,
                    turn_reason,
                )
            left_text = _words_text(sentence.words[chunk_start : word_index + 1])
            right_text = _words_text(sentence.words[word_index + 1 :])
            gap_seconds = _effective_word_gap_seconds(
                sentence.words[word_index],
                sentence.words[word_index + 1],
            )
            if turn_reason is not None and left_text and right_text:
                speaker_turn_candidates.append(
                    SpeakerTurnCandidate(
                        segment_position=segment_position,
                        sentence_index=sentence_index,
                        word_index=word_index,
                        gap_seconds=max(gap_seconds, 0.0),
                        reason=turn_reason,
                        left_text=left_text,
                        right_text=right_text,
                        boundary_accepted=reason is not None,
                    )
                )
            if reason is None:
                continue

            if not left_text or not right_text:
                continue

            boundaries.append(word_index)
            decisions.append(
                SentenceBoundaryDecision(
                    segment_position=segment_position,
                    sentence_index=sentence_index,
                    word_index=word_index,
                    gap_seconds=max(gap_seconds, 0.0),
                    reason=reason,
                    left_text=left_text,
                    right_text=right_text,
                )
            )
            chunk_start = word_index + 1

        if not boundaries:
            return (
                (sentence,),
                (),
                tuple(speaker_turn_candidates),
                tuple(cross_segment_merges),
            )

        parts: list[Sentence] = []
        start_index = 0
        for boundary, decision in zip(boundaries, decisions, strict=True):
            words = sentence.words[start_index : boundary + 1]
            if (decision.reason != "independent_predicate_roots"
                    and _is_extended_alignment_word(words[-1])):
                words = _trim_extended_boundary_word(words)
            parts.append(
                _sentence_from_words(
                    words,
                    is_question=(
                        decision.reason in {
                            "sentence_final_question_particle",
                            "independent_polite_question_restart",
                            "question_answer_transition",
                            "asr_question_answer_transition",
                        }
                        or _ends_with_question_mark(decision.left_text)
                    ),
                    asr_boundary_word_indexes=_slice_asr_boundaries(
                        sentence.asr_boundary_word_indexes,
                        start_index,
                        boundary + 1,
                    ),
                )
            )
            start_index = boundary + 1

        parts.append(
            _sentence_from_words(
                sentence.words[start_index:],
                asr_boundary_word_indexes=_slice_asr_boundaries(
                    sentence.asr_boundary_word_indexes,
                    start_index,
                    len(sentence.words),
                ),
            )
        )
        return (
            tuple(parts),
            tuple(decisions),
            tuple(speaker_turn_candidates),
            tuple(cross_segment_merges),
        )

    def _internal_asr_merge_decision(
        self,
        segment_position: int,
        sentence: Sentence,
        chunk_start: int,
        word_index: int,
        is_asr_boundary: bool,
    ) -> CrossSegmentMergeDecision | None:
        if not is_asr_boundary or self.morphological_analyzer is None:
            return None
        left = _sentence_from_words(sentence.words[chunk_start : word_index + 1])
        right = _sentence_from_words(sentence.words[word_index + 1 :])
        if _unmarked_utterance_restart(left.text, right.text, self.morphological_analyzer, True):
            return None
        if _conversation_restart_boundary(left.text, right.text, self.morphological_analyzer):
            return None
        if (left.words and _word_text(left.words[-1]) == "か"
                and _independent_polite_question_restart(
                    left.text, right.text,
                    self.morphological_analyzer.analyze(_compact_text(left.text)),
                    self.morphological_analyzer.analyze(_compact_text(right.text)))):
            return None
        gap_seconds = _effective_word_gap_seconds(
            sentence.words[word_index],
            sentence.words[word_index + 1],
        )
        score, evidence, has_fragment = _cross_segment_merge_score(
            left,
            right,
            gap_seconds,
            self.morphological_analyzer,
        )
        config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
        allowed_gap = (
            config.max_cross_segment_fragment_gap_seconds
            if has_fragment
            else config.max_cross_segment_grammar_gap_seconds
        )
        if (
            gap_seconds > allowed_gap
            or score < config.cross_segment_merge_score_threshold
            or _starts_independent_discourse(right.text)
            or _starts_topic_shift_expression(
                self.morphological_analyzer.analyze(_compact_text(right.text))
            )
            or (
                _starts_cross_segment_response(
                    right.text,
                    self.morphological_analyzer.analyze(_compact_text(right.text)),
                )
                and not has_fragment
            )
        ):
            return None
        return CrossSegmentMergeDecision(
            left_segment_position=segment_position,
            right_segment_position=segment_position,
            word_index=word_index,
            left_end_seconds=left.time_range.end_seconds,
            right_start_seconds=right.time_range.start_seconds,
            gap_seconds=max(gap_seconds, 0.0),
            score=score,
            reason=(
                "cross_asr_word_fragment_reconstruction"
                if has_fragment
                else "cross_asr_syntactic_continuation"
            ),
            left_text=left.text,
            right_text=right.text,
            evidence=evidence,
        )

    def _boundary_reason(
        self,
        words: tuple[Word, ...],
        chunk_start: int,
        word_index: int,
        is_asr_boundary: bool = False,
        speaker_turn_reason: str | None = None,
    ) -> str | None:
        current_text = _word_text(words[word_index])
        left_text = _words_text(words[chunk_start : word_index + 1])
        if _ends_with_terminal_mark(current_text, self.terminal_marks):
            return "terminal_mark"

        if _ends_with_terminal_mark(left_text, self.terminal_marks):
            return "terminal_mark"

        gap_seconds = _effective_word_gap_seconds(
            words[word_index], words[word_index + 1]
        )
        right_text = _words_text(words[word_index + 1 :])
        # Aligned units are characters, so a candidate can fall inside a
        # morpheme (起こし|か|ね|ません, 防ぎたい|か|ら). Every rule below
        # assumes a morpheme-level candidate; without punctuation evidence a
        # sentence cannot end inside a word.
        if (self.morphological_analyzer is not None
                and not _has_morpheme_boundary_at(
                    _compact_text(left_text + right_text),
                    len(_compact_text(left_text)),
                    self.morphological_analyzer)):
            return None
        if (self.morphological_analyzer is not None
                and _crosses_conjectural_copula(left_text, right_text, self.morphological_analyzer)):
            return None
        if (
            current_text == "か"
            and self.morphological_analyzer is not None
            and gap_seconds <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
            and _crosses_fixed_auxiliary_chain(left_text, right_text)
        ):
            return None
        if (self.morphological_analyzer is not None
                and current_text in {'ん', 'い', 'が', 'て'}
                and _conversation_restart_boundary(left_text, right_text, self.morphological_analyzer)):
            return 'conversation_restart_boundary'
        if (self.morphological_analyzer is not None
                and words[word_index].time_range.duration_seconds >= 0.4
                and words[word_index].time_range.duration_seconds >= 2 * max(
                    words[word_index + 1].time_range.duration_seconds, 0.1)
                and _independent_adverbial_response(left_text, right_text,
                                                    self.morphological_analyzer)):
            return "independent_short_response"
        has_speaker_turn_boundary = bool(
            speaker_turn_reason is not None
            and self.morphological_analyzer is not None
            and _speaker_turn_supports_sentence_boundary(
                left_text,
                right_text,
                speaker_turn_reason,
                self.morphological_analyzer,
            )
        )
        compact_left = _compact_text(left_text)
        compact_right = _compact_text(right_text)
        if compact_left.endswith('か') and self.morphological_analyzer is not None:
            joined = compact_left + compact_right
            if len(compact_left) in paired_alternative_offsets(joined, _sentence_dependencies(joined)):
                return None
        # A turn heuristic can mistake an attached continuation for a short answer.
        polar_question_edge = compact_left.endswith("か") and compact_right.startswith("どうか")
        causal_edge = compact_left.endswith("の") and compact_right.startswith("で")
        if ((causal_edge or compact_left.endswith(
                ("て", "で", "と", "か", "どう", "いう", "言う", "ことが", "ことも", "事が", "事も")))
                and (not has_speaker_turn_boundary or polar_question_edge or causal_edge)
                and self.morphological_analyzer is not None):
            joined = compact_left + compact_right
            if len(compact_left) in necessary_predicate_link_offsets(
                joined, _sentence_dependencies(joined), self.morphological_analyzer.analyze(joined)
            ):
                return None
        if (compact_left.endswith("か") and not has_speaker_turn_boundary
                and self.morphological_analyzer is not None):
            joined = compact_left + _compact_text(right_text)
            if len(compact_left) in embedded_question_offsets(
                joined, _sentence_dependencies(joined), self.morphological_analyzer.analyze(joined)
            ):
                return None
        if (not has_speaker_turn_boundary
                and len(compact_left) in attached_clause_ending_offsets(
                    compact_left + _compact_text(right_text)
                )):
            return None
        if (
            not has_speaker_turn_boundary
            and self.morphological_analyzer is not None
            and _crosses_sentence_final_particle_chain(
                left_text, right_text, self.morphological_analyzer
            )
        ):
            return None
        if (
            _starts_with_sentence_final_particle(right_text)
            and not has_speaker_turn_boundary
            and not (current_text == "か" and self.morphological_analyzer is not None
                     and _independent_polite_question_before_predicate(
                         _compact_text(left_text), _compact_text(right_text)))
        ):
            return None
        if _starts_with_dependent_continuation(right_text):
            return None

        if self.morphological_analyzer is not None:
            restart = _unmarked_utterance_restart(
                left_text, right_text, self.morphological_analyzer, is_asr_boundary
            )
            if restart is not None:
                return restart

        if (current_text == "か" and self.morphological_analyzer is not None
                and _independent_polite_question_restart(
                    left_text, right_text,
                    self.morphological_analyzer.analyze(_compact_text(left_text)),
                    self.morphological_analyzer.analyze(_compact_text(right_text)))):
            return "independent_polite_question_restart"

        if (current_text == "か" and self.morphological_analyzer is not None
                and not has_speaker_turn_boundary
                and gap_seconds <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
                and _embedded_question_dependency(_compact_text(left_text), _compact_text(right_text))):
            return None

        if current_text == "か" and _has_question_boundary_evidence(
            words,
            chunk_start,
            word_index,
            self.sentence_final_suffixes,
        ):
            return "sentence_final_question_particle"

        if (current_text == "か" and self.morphological_analyzer is not None
                and _independent_polite_question_before_predicate(
                    _compact_text(left_text), _compact_text(right_text))):
            return "sentence_final_question_particle"

        if (self.morphological_analyzer is not None
                and gap_seconds < _STRONG_PAUSE_SECONDS
                and not (is_asr_boundary and _has_high_confidence_clause_restart(
                    left_text, right_text, self.morphological_analyzer,
                    self.sentence_final_suffixes)
                    and (left_morphemes := self.morphological_analyzer.analyze(_compact_text(left_text)))
                    and _is_complete_clause(left_morphemes))
                and _independent_predicates_with_distinct_roots(
                    left_text, right_text, self.morphological_analyzer)):
            return "independent_predicate_roots"

        if (self.morphological_analyzer is not None
                and not (is_asr_boundary and _has_high_confidence_clause_restart(
                    left_text, right_text, self.morphological_analyzer,
                    self.sentence_final_suffixes))
                and _closed_clause_restart(left_text, right_text, self.morphological_analyzer)):
            return "independent_predicate_roots"

        if right_text[:1].isdigit() and not _looks_sentence_final(
            left_text,
            self.sentence_final_suffixes,
        ):
            return None

        has_trusted_asr_restart = bool(
            self.morphological_analyzer is not None
            and is_asr_boundary
            and _word_gap_seconds(words[word_index], words[word_index + 1])
            < self.min_pause_seconds
            and _has_high_confidence_clause_restart(
                left_text,
                right_text,
                self.morphological_analyzer,
                self.sentence_final_suffixes,
            )
        )
        has_extended_conjunctive_continuation = bool(
            self.morphological_analyzer is not None
            and _is_extended_alignment_word(words[word_index])
            and _word_gap_seconds(words[word_index], words[word_index + 1])
            <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_dependent_continuation_gap_seconds
            and not has_trusted_asr_restart
            and not has_speaker_turn_boundary
            and _has_conjunctive_predicate_continuation(
                left_text,
                right_text,
                self.morphological_analyzer,
            )
        )
        if has_extended_conjunctive_continuation:
            return None
        if (
            self.morphological_analyzer is not None
            and gap_seconds
            <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_syntactic_dependency_gap_seconds
            and not has_trusted_asr_restart
            and not has_speaker_turn_boundary
            and _has_cross_boundary_morphological_dependency(
                left_text,
                right_text,
                self.morphological_analyzer,
            )
        ):
            return None

        if gap_seconds >= _STRONG_PAUSE_SECONDS:
            return "strong_pause"

        if self.morphological_analyzer is not None:
            left = self.morphological_analyzer.analyze(_compact_text(left_text))
            right = self.morphological_analyzer.analyze(_compact_text(right_text))
            relative_pause = gap_seconds / max(
                _reasonable_word_duration_seconds(words[word_index]),
                _reasonable_word_duration_seconds(words[word_index + 1]),
                0.1,
            )
            if (
                left
                and right
                and _is_question_clause(left)
                and not _is_attached_discourse_prefix(left_text, right_text)
                and _starts_independent_clause(right)
                and gap_seconds
                >= self.min_pause_seconds
                * DEFAULT_SENTENCE_BOUNDARY_CONFIG.question_answer_min_pause_ratio
                and relative_pause
                >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.question_answer_min_relative_pause
            ):
                return "question_answer_transition"
            if (
                left
                and right
                and _ends_in_connective_form(left)
                and _starts_independent_response(right)
                and gap_seconds
                >= self.min_pause_seconds
                * DEFAULT_SENTENCE_BOUNDARY_CONFIG.connective_response_min_pause_ratio
                and relative_pause
                >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.connective_response_min_relative_pause
            ):
                return "connective_response_transition"
            if (
                left
                and right
                and _is_complete_clause(left)
                and _starts_structural_restart(right)
                and gap_seconds >= self.min_pause_seconds
            ):
                return "structural_restart"

        if _looks_sentence_final(left_text, self.sentence_final_suffixes):
            if gap_seconds >= self.min_pause_seconds:
                return "pause_after_sentence_final"

        if is_asr_boundary and self.morphological_analyzer is not None:
            left = self.morphological_analyzer.analyze(_compact_text(left_text))
            right = self.morphological_analyzer.analyze(_compact_text(right_text))
            if left and right and _starts_structural_restart(right):
                return "asr_structural_restart"
            if left and right and _is_complete_clause(left) and _starts_independent_clause(right):
                if (_is_question_clause(left) and _is_strong_independent_start(right[0])
                        and not _is_attached_discourse_prefix(left_text, right_text)):
                    return "asr_question_answer_transition"
                return "asr_complete_clause_independent_start"

        if has_speaker_turn_boundary:
            return "speaker_turn_supported_boundary"

        return None


def _restore_acoustic_veto_edges(segments, original, merges, accepted):
    """Restore only a scored merge edge present in the original aligned audio."""
    originals = [s for g in original for s in g.sentences if s.words]
    source_edges = {(a.words[-1], b.words[0]) for a, b in zip(originals, originals[1:])}
    merged = {(m.left_end_seconds, m.right_start_seconds) for m in merges}
    allowed = merged.intersection(accepted)
    updated, decisions = [], []
    for segment in segments:
        parts = []
        for n, sentence in enumerate(segment.sentences):
            words = sentence.words
            edges = _asr_boundary_word_indexes(sentence)
            cuts = []
            start = 0
            for i in sorted(edges):
                left_end = words[i - 1].time_range.end_seconds
                right_start = words[i].time_range.start_seconds
                if ((words[i - 1], words[i]) in source_edges
                        and (left_end, right_start) in allowed
                        and left_end - words[start].time_range.start_seconds >= 1.0
                        and words[-1].time_range.end_seconds - right_start >= 1.0):
                    cuts.append(i)
                    start = i
            if not cuts:
                parts.append(sentence)
                continue
            for i in cuts:
                decisions.append(SentenceBoundaryDecision(
                    segment.position, n, i - 1, _word_gap_seconds(words[i - 1], words[i]),
                    "acoustic_cross_segment_merge_veto", _words_text(words[:i]), _words_text(words[i:]),
                ))
            bounds = (0, *cuts, len(words))
            for lo, hi in zip(bounds, bounds[1:]):
                part = _sentence_from_words(
                    words[lo:hi], asr_boundary_word_indexes=_slice_asr_boundaries(edges, lo, hi),
                )
                parts.append(replace(
                    part, anomaly_kinds=sentence.anomaly_kinds,
                    excluded_from_language_evaluation=sentence.excluded_from_language_evaluation,
                    learning_words_suppressed=sentence.learning_words_suppressed,
                ))
        updated.append(replace(segment, sentences=tuple(parts)))
    return tuple(updated), tuple(decisions)


def _split_reference_handoffs(segments, original_segments, original_edges, anchors, analyzer):
    if not anchors:
        return segments, ()
    original_text = normalize_reference_text("".join(segment.text for segment in original_segments))
    updated, decisions = [], []
    for segment in segments:
        parts = []
        for sentence_index, sentence in enumerate(segment.sentences):
            words = sentence.words
            boundaries = tuple(sorted(_asr_boundary_word_indexes(sentence)))
            cuts = []
            for index in boundaries:
                if (words[index - 1], words[index]) not in original_edges:
                    continue
                left = _words_text(words[:index])
                right = _words_text(words[index:])
                left_compact = normalize_reference_text(left)
                right_compact = normalize_reference_text(right)
                if words[index - 1].time_range.end_seconds > words[index].time_range.start_seconds:
                    continue
                matched = False
                for before, after in anchors:
                    left_size = min(len(before), len(left_compact))
                    right_size = min(len(after), len(right_compact))
                    # Short replies need their full text; otherwise require
                    # substantial context on each side, not just a shared particle.
                    if left_size < min(8, len(before)) or right_size < min(8, len(after)):
                        continue
                    left_context = before[-left_size:]
                    right_context = after[:right_size]
                    if (left_compact.endswith(left_context) and right_compact.startswith(right_context)
                            and original_text.count(left_context + right_context) == 1):
                        matched = True
                        break
                if not matched:
                    continue
                cuts.append(index)
                decisions.append(SentenceBoundaryDecision(
                    segment.position, sentence_index, index - 1,
                    max(0., _effective_word_gap_seconds(words[index - 1], words[index])),
                    "reference_speaker_handoff", left, right,
                ))
            if not cuts:
                parts.append(sentence)
                continue
            bounds = (0, *cuts, len(words))
            for start, end in zip(bounds, bounds[1:]):
                part = _sentence_from_words(
                    words[start:end], asr_boundary_word_indexes=_slice_asr_boundaries(boundaries, start, end),
                )
                parts.append(replace(
                    part, anomaly_kinds=sentence.anomaly_kinds,
                    excluded_from_language_evaluation=sentence.excluded_from_language_evaluation,
                    learning_words_suppressed=sentence.learning_words_suppressed,
                ))
        updated.append(replace(segment, sentences=tuple(parts)) if tuple(parts) != segment.sentences else segment)
    return tuple(updated), tuple(decisions)


def _has_schedule_after_group_request(left_tokens, right, right_tokens, next_text, analyzer):
    """Recognize an explicit group asked to go, followed by a separate schedule."""
    # The acting group belongs to the request. The right-hand topic has a
    # duration and a following time-specific program, rather than acting.
    quantity = r"[0-9０-９一二三四五六七八九十百]+"
    if len(left_tokens) < 3:
        return False
    motion_index = len(left_tokens) - 3
    if (motion_index >= 2 and left_tokens[motion_index].dictionary_form in {"来る", "くる"}
            and left_tokens[motion_index - 1].surface == "て"):
        motion_index -= 2
    if left_tokens[motion_index].dictionary_form not in {"行く", "いく", "向かう"}:
        return False
    actor_context = "".join(token.surface for token in left_tokens[:motion_index])
    if not re.search(quantity + r"人で$", actor_context):
        return False
    if not (right_tokens[0].part_of_speech[:1] == ("名詞",)
            and right_tokens[-1].conjugation_type == "助動詞-ダ"
            and re.fullmatch(r"[^は。！？!?、]+は" + quantity + r"(?:日間|週間|か月間|時間)で", _compact_text(right))):
        return False
    match = re.match(r"[^。！？!?]{1,64}[。！？!?]", _compact_text(next_text))
    if match is None:
        return False
    continuation = re.sub(r"^(?:えっと|ええと|あの)[、,]", "", match.group())
    time_topic = r"(?:[月火水木金土日]曜日|初日|最終日|" + quantity + r"日(?:目)?)は"
    return bool(re.match(time_topic, continuation) and _is_complete_clause(analyzer.analyze(continuation)))


def _split_acoustic_requests(segments, analyzer, source_path, original_edges, original_segments):
    """Recover supported request endings after grammar-based merges finish."""
    updated = []
    decisions = []
    lookahead = {}
    for left_segment, right_segment in zip(original_segments, original_segments[1:]):
        if left_segment.sentences and right_segment.sentences:
            last_sentence = left_segment.sentences[-1]
            first_sentence = right_segment.sentences[0]
            gap = first_sentence.time_range.start_seconds - last_sentence.time_range.end_seconds
            if last_sentence.words and 0 <= gap < _STRONG_PAUSE_SECONDS:
                lookahead[last_sentence.words[-1]] = first_sentence.text
    for segment in segments:
        parts = []
        for sentence_index, sentence in enumerate(segment.sentences):
            start = 0
            boundaries = tuple(sorted(_asr_boundary_word_indexes(sentence)))
            for index in boundaries:
                current, following = sentence.words[index - 1:index + 1]
                if ((current, following) not in original_edges
                        or following.time_range.start_seconds - current.time_range.start_seconds < .45):
                    continue
                left = _words_text(sentence.words[start:index])
                right = _words_text(sentence.words[index:])
                left_tokens = analyzer.analyze(_compact_text(left))
                if len(left_tokens) < 2:
                    continue
                previous, last = left_tokens[-2:]
                request = (
                    "命令形" in last.conjugation_form
                    or (previous.surface in {"て", "で"}
                        and previous.part_of_speech[:2] == ("助詞", "接続助詞")
                        and last.dictionary_form in {"くれる", "もらえる", "いただける", "くださる"}
                        and _is_complete_clause(left_tokens))
                )
                if not request or _starts_dependent_quotative_continuation(right) or right.startswith(("ように", "といった")):
                    continue
                right_tokens = analyzer.analyze(_compact_text(right))
                if not right_tokens or _is_functional_continuation(right_tokens[0]):
                    continue
                right_complete = (_is_complete_clause(right_tokens)
                        or (right_tokens[-1].part_of_speech[:2] == ("助詞", "接続助詞")
                            and len(right_tokens) > 1 and _is_complete_clause(right_tokens[:-1])))
                next_text = lookahead.get(sentence.words[-1])
                schedule = bool(
                    not right_complete and next_text
                    and _has_schedule_after_group_request(left_tokens, right, right_tokens, next_text, analyzer)
                )
                if not right_complete and not schedule:
                    continue
                quiet_start = request_pause(
                    source_path, current.time_range.start_seconds, following.time_range.start_seconds,
                )
                if quiet_start is None:
                    continue
                compact_left, compact_right = map(_compact_text, (left, right))
                offset = len(compact_left)
                crosses_modifier = any(
                    token.relation == "acl" and token.end <= offset <= token.head_start
                    for token in _sentence_dependencies(compact_left + compact_right)
                )
                if crosses_modifier and not schedule and not has_terminal_rise(source_path, quiet_start):
                    continue
                parts.append(replace(
                    _sentence_from_words(
                        sentence.words[start:index],
                        asr_boundary_word_indexes=_slice_asr_boundaries(boundaries, start, index),
                    ),
                    anomaly_kinds=sentence.anomaly_kinds,
                    excluded_from_language_evaluation=sentence.excluded_from_language_evaluation,
                    learning_words_suppressed=sentence.learning_words_suppressed,
                ))
                decisions.append(SentenceBoundaryDecision(
                    segment.position, sentence_index, index - 1,
                    max(0., _effective_word_gap_seconds(current, following)),
                    "request_before_schedule" if schedule else "acoustic_request_boundary", left, right,
                ))
                start = index
            if start:
                parts.append(replace(
                    _sentence_from_words(
                        sentence.words[start:],
                        asr_boundary_word_indexes=_slice_asr_boundaries(boundaries, start, len(sentence.words)),
                    ),
                    anomaly_kinds=sentence.anomaly_kinds,
                    excluded_from_language_evaluation=sentence.excluded_from_language_evaluation,
                    learning_words_suppressed=sentence.learning_words_suppressed,
                ))
            else:
                parts.append(sentence)
        updated.append(replace(segment, sentences=tuple(parts)) if tuple(parts) != segment.sentences else segment)
    return tuple(updated), tuple(decisions)


def _sentence_from_words(
    words: tuple[Word, ...],
    *,
    is_question: bool = False,
    asr_boundary_word_indexes: tuple[int, ...] = (),
) -> Sentence:
    if not words:
        raise ValueError("words must not be empty.")

    return Sentence(
        text=_words_text(words),
        time_range=TimeRange(
            words[0].time_range.start_seconds,
            words[-1].time_range.end_seconds,
        ),
        words=words,
        is_question=is_question,
        asr_boundary_word_indexes=asr_boundary_word_indexes,
    )


def _word_gap_seconds(current: Word, nxt: Word) -> float:
    return nxt.time_range.start_seconds - current.time_range.end_seconds


def _effective_word_gap_seconds(current: Word, nxt: Word) -> float:
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    maximum_speech_duration = max(
        len(_word_text(current)), 1
    ) * config.max_aligned_word_seconds_per_character
    estimated_end = min(
        current.time_range.end_seconds,
        current.time_range.start_seconds + maximum_speech_duration,
    )
    return nxt.time_range.start_seconds - estimated_end


def _words_text(words: tuple[Word, ...]) -> str:
    return "".join(_word_text(word) for word in words).strip()


def _asr_boundary_word_indexes(sentence: Sentence) -> frozenset[int]:
    """Map whitespace retained by ASR text back to aligned-word boundaries."""
    compact_cursor = 0
    text_boundaries: set[int] = set()
    for character in sentence.text:
        if character.isspace():
            if compact_cursor:
                text_boundaries.add(compact_cursor)
        else:
            compact_cursor += 1

    indexes: set[int] = set(sentence.asr_boundary_word_indexes)
    word_cursor = 0
    for index, word in enumerate(sentence.words[:-1]):
        word_cursor += len(_compact_text(_word_text(word)))
        if word_cursor in text_boundaries:
            indexes.add(index + 1)
    return frozenset(indexes)


def _slice_asr_boundaries(
    boundaries: tuple[int, ...],
    start: int,
    end: int,
) -> tuple[int, ...]:
    return tuple(index - start for index in boundaries if start < index < end)


def _reasonable_word_duration_seconds(word: Word) -> float:
    return max(
        min(
            word.time_range.duration_seconds,
            max(len(_word_text(word)), 1)
            * DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_aligned_word_seconds_per_character,
        ),
        0.1,
    )


def _word_text(word: Word) -> str:
    return unicodedata.normalize("NFKC", word.text).strip()


@dataclass(frozen=True, slots=True)
class _NumberingCandidate:
    word_index: int
    value: int
    start_seconds: float
    has_lexical_host: bool


@dataclass(frozen=True, slots=True)
class _OwnedSentence:
    owner: int
    sentence: Sentence


@dataclass(frozen=True, slots=True)
class _EmbeddedNumberingCandidate:
    entry_index: int
    word_index: int
    value: int
    start_seconds: float


def _structured_numbering_start_indexes(
    words: tuple[Word, ...],
    analyzer: JapaneseMorphologicalAnalyzer | None,
    asr_boundaries: frozenset[int],
) -> frozenset[int]:
    if analyzer is None or len(words) < 3:
        return frozenset()
    all_candidates = tuple(
        candidate
        for index, word in enumerate(words)
        if (
            candidate := _numbering_candidate(
                words,
                index,
                word,
                analyzer,
                asr_boundaries,
            )
        )
        is not None
    )
    candidates = tuple(
        candidate for candidate in all_candidates if not candidate.has_lexical_host
    )
    if len(candidates) < DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length:
        return frozenset()

    starts: set[int] = set()
    run_start = 0
    while run_start < len(candidates):
        run_end = run_start + 1
        while run_end < len(candidates) and _continues_numbering_run(
            candidates[run_end - 1],
            candidates[run_end],
            words,
        ):
            run_end += 1
        run = candidates[run_start:run_end]
        if len(run) >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length:
            starts.update(item.word_index for item in run if item.word_index > 0)
            restart = next(
                (
                    item
                    for item in all_candidates
                    if item.word_index > run[-1].word_index
                ),
                None,
            )
            if restart is not None and _is_numbering_restart(
                run,
                restart,
                words,
                asr_boundaries,
            ):
                starts.add(restart.word_index)
        run_start = run_end
    return frozenset(starts)


def _numbering_candidate(
    words: tuple[Word, ...],
    index: int,
    word: Word,
    analyzer: JapaneseMorphologicalAnalyzer,
    blocked_host_boundaries: frozenset[int] = frozenset(),
) -> _NumberingCandidate | None:
    normalized = _compact_text(_word_text(word))
    digits = "".join(character for character in normalized if character.isdecimal())
    if not digits or any(
        not character.isdecimal()
        and not unicodedata.category(character).startswith("P")
        for character in normalized
    ):
        return None
    value = int(digits)
    if value <= 0:
        return None
    return _NumberingCandidate(
        index,
        value,
        word.time_range.start_seconds,
        _number_has_lexical_host(
            words,
            index,
            analyzer,
            blocked_host_boundaries,
        ),
    )


def _number_has_lexical_host(
    words: tuple[Word, ...],
    index: int,
    analyzer: JapaneseMorphologicalAnalyzer,
    blocked_host_boundaries: frozenset[int] = frozenset(),
) -> bool:
    if not 0 <= index < len(words) or index + 1 in blocked_host_boundaries:
        return False
    number_text = _compact_text(_word_text(words[index]))
    max_lookahead_words = 8
    for end in range(index + 1, min(len(words), index + max_lookahead_words) + 1):
        analyzed = analyzer.analyze(
            _compact_text(_words_text(words[index:end]))
        )
        host = _number_host_morpheme(analyzed, number_text)
        if host is not None:
            return _is_quantity_host(host)
    return False


def _number_host_morpheme(
    morphemes: tuple[JapaneseMorpheme, ...],
    number_text: str,
) -> JapaneseMorpheme | None:
    if not morphemes:
        return None
    first = morphemes[0]
    if _is_numeric_morpheme(first):
        return morphemes[1] if len(morphemes) > 1 else None

    # Sudachi can analyze compact quantities such as "1人" as one noun.
    if first.surface.startswith(number_text) and first.surface != number_text:
        return first
    return None


def _is_quantity_host(morpheme: JapaneseMorpheme) -> bool:
    if not morpheme.part_of_speech:
        return False
    major = morpheme.part_of_speech[0]
    minor = morpheme.part_of_speech[1] if len(morpheme.part_of_speech) > 1 else ""
    detail = morpheme.part_of_speech[2] if len(morpheme.part_of_speech) > 2 else ""
    return bool(
        (
            major == "接尾辞"
            and minor == "名詞的"
            and detail in {"助数詞", "一般"}
        )
        or (major == "名詞" and "助数詞可能" in morpheme.part_of_speech)
        or (
            major == "名詞"
            and minor == "普通名詞"
            and detail in {"副詞可能", "助数詞可能"}
            and any(character.isdecimal() for character in morpheme.surface)
            and not morpheme.surface.isdecimal()
        )
    )


def _continues_numbering_run(
    previous: _NumberingCandidate,
    current: _NumberingCandidate,
    words: tuple[Word, ...],
) -> bool:
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    body = _compact_text(
        _words_text(words[previous.word_index + 1 : current.word_index])
    )
    return bool(
        current.value == previous.value + 1
        and current.start_seconds - previous.start_seconds
        <= config.numbering_region_max_item_gap_seconds
        and len(body) >= config.numbering_region_min_body_characters
    )


def _is_numbering_restart(
    run: tuple[_NumberingCandidate, ...],
    candidate: _NumberingCandidate,
    words: tuple[Word, ...],
    asr_boundaries: frozenset[int],
) -> bool:
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    previous = run[-1]
    body = _compact_text(
        _words_text(words[previous.word_index + 1 : candidate.word_index])
    )
    if (
        candidate.value > run[0].value
        or candidate.start_seconds - previous.start_seconds
        > config.numbering_region_max_item_gap_seconds
        or len(body) < config.numbering_region_min_body_characters
    ):
        return False
    if candidate.word_index in asr_boundaries:
        return True
    prior = words[candidate.word_index - 1]
    current = words[candidate.word_index]
    return _effective_word_gap_seconds(prior, current) >= config.min_pause_seconds


def _resolve_cross_segment_numbering_bodies(
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer | None,
    *,
    source_path=None,
) -> tuple[tuple[Segment, ...], tuple[SentenceBoundaryDecision, ...]]:
    if analyzer is None:
        return segments, ()
    entries = [
        _OwnedSentence(owner, sentence)
        for owner, segment in enumerate(segments)
        for sentence in segment.sentences
    ]
    decisions: list[SentenceBoundaryDecision] = []
    decisions.extend(_restore_detached_question_labels(entries, segments, analyzer, source_path))
    entries, duplicate_heads = _remove_duplicate_option_label_heads(entries, segments, analyzer)
    decisions.extend(duplicate_heads)
    entries, quantity_decisions = _merge_cross_sentence_quantities(
        entries,
        segments,
        analyzer,
    )
    decisions.extend(quantity_decisions)
    entries, embedded_decisions = _split_confirmed_embedded_numbering(
        entries,
        segments,
        analyzer,
    )
    decisions.extend(embedded_decisions)
    entries, retrospective_decisions = _attach_confirmed_numbering_bodies(
        entries,
        segments,
        analyzer,
    )
    decisions.extend(retrospective_decisions)
    run: list[int] = []
    trusted: list[bool] = []
    index = 0
    while index < len(entries):
        current = entries[index]
        numbered = _leading_structural_number_and_body(current.sentence, analyzer)
        if numbered is None:
            run.clear()
            trusted.clear()
            index += 1
            continue
        value, body = numbered
        if run and value == run[-1] + 1:
            run.append(value)
            trusted.append(not _number_has_lexical_host(current.sentence.words, 0, analyzer))
        else:
            run = [value]
            trusted = [not _number_has_lexical_host(current.sentence.words, 0, analyzer)]

        if (len(run) >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length
                and sum(trusted) >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length - 1):
            # Separate a strongly paused, ASR-marked question label only after
            # a confirmed item sequence, never by matching a trailing digit alone.
            for edge in sorted(_asr_boundary_word_indexes(current.sentence)):
                suffix = _leading_number_and_body(_words_text(current.sentence.words[edge:]))
                prefix_words = current.sentence.words[:edge]
                prefix = analyzer.analyze(_compact_text(_words_text(prefix_words)))
                if (suffix and suffix[1] == "番" and suffix[0] <= value and prefix_words
                        and prefix and prefix[-1].part_of_speech[0] not in {"助詞", "接頭辞"}
                        and _effective_word_gap_seconds(prefix_words[-1], current.sentence.words[edge])
                        >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds):
                    label = _sentence_from_words(current.sentence.words[edge:])
                    entries[index] = _OwnedSentence(current.owner, _sentence_from_words(prefix_words))
                    entries.insert(index + 1, _OwnedSentence(current.owner, label))
                    decisions.append(_cross_numbering_decision(
                        segments, current, label, "confirmed_items_next_question_label"))
                    current = entries[index]
                    break
            if not body and index + 1 < len(entries):
                nxt = entries[index + 1]
                if _can_attach_numbering_body(current.sentence, nxt.sentence, analyzer):
                    entries[index] = _OwnedSentence(
                        current.owner,
                        _join_numbering_sentences(current.sentence, nxt.sentence),
                    )
                    decisions.append(
                        _cross_numbering_decision(
                            segments,
                            current,
                            nxt.sentence,
                            "cross_asr_numbering_body",
                        )
                    )
                    del entries[index + 1]
                    current = entries[index]

            expected = run[-1] + 1
            if index + 1 < len(entries):
                nxt = entries[index + 1]
                candidate_index = _embedded_expected_number_index(
                    nxt.sentence.words,
                    expected,
                    analyzer,
                )
                if candidate_index is not None and _can_move_numbering_prefix(
                    current.sentence,
                    nxt.sentence,
                    candidate_index,
                    analyzer,
                ):
                    prefix = nxt.sentence.words[:candidate_index]
                    remainder = nxt.sentence.words[candidate_index:]
                    entries[index] = _OwnedSentence(
                        current.owner,
                        _join_numbering_sentences(
                            current.sentence,
                            _sentence_from_words(prefix),
                        ),
                    )
                    entries[index + 1] = _OwnedSentence(
                        nxt.owner,
                        _sentence_from_words(remainder),
                    )
                    decisions.append(
                        _cross_numbering_decision(
                            segments,
                            current,
                            entries[index + 1].sentence,
                            "cross_asr_numbering_prefix",
                        )
                    )
        index += 1
    entries, duplicate_decisions = _remove_duplicate_question_label_tails(entries, segments, analyzer)
    decisions.extend(duplicate_decisions)
    return _rebuild_owned_segments(entries), tuple(decisions)


def _remove_duplicate_question_label_tails(
    entries: list[_OwnedSentence],
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[list[_OwnedSentence], tuple[SentenceBoundaryDecision, ...]]:
    """Remove an unsupported short trailing digit echoed by the next question label.

    Require a confirmed option run, ASR edge, near-zero alignment duration and
    zero confidence, a held preceding word, and the same imminent number+番.
    A missing score or low score alone never authorizes text deletion.
    """
    run = []
    trusted = []
    decisions = []
    for index in range(len(entries) - 1):
        current, following = entries[index:index + 2]
        numbered = _leading_structural_number_and_body(current.sentence, analyzer)
        # A separately aligned option marker can fuse with the body's initial
        # numeral (e.g. an option followed by a counted noun). Require the ASR
        # edge and that precise numeric fusion; do not waive quantity guards
        # for ordinary number + counter expressions.
        raw_numbered = _leading_number_and_body(current.sentence.text)
        analysis = analyzer.analyze(_compact_text(current.sentence.text))
        separate_numeric_prefix = bool(
            raw_numbered and analysis and current.sentence.words
            and 1 in _asr_boundary_word_indexes(current.sentence)
            and _compact_text(current.sentence.words[0].text) == str(raw_numbered[0])
            and _is_numeric_morpheme(analysis[0])
            and analysis[0].surface.startswith(str(raw_numbered[0]))
            and analysis[0].surface != str(raw_numbered[0])
        )
        if numbered is None and separate_numeric_prefix:
            numbered = raw_numbered
        if numbered is None:
            run, trusted = [], []
            continue
        value = numbered[0]
        is_trusted = separate_numeric_prefix or not _number_has_lexical_host(
            current.sentence.words, 0, analyzer)
        if run and value == run[-1] + 1:
            run.append(value)
            trusted.append(is_trusted)
        else:
            run = [value]
            trusted = [is_trusted]
        words = current.sentence.words
        next_label = _leading_number_and_body(following.sentence.text)
        if (len(run) < DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length
                or run[0] != 1 or sum(trusted) < DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length - 1
                or len(words) < 3 or not next_label
                or not next_label[1].startswith("番") or next_label[1].startswith("番目")):
            continue
        tail = words[-1]
        if (len(_compact_text(tail.text)) != 1 or not _compact_text(tail.text).isdecimal()
                or int(_compact_text(tail.text)) != next_label[0]
                or tail.confidence != 0.0 or tail.time_range.duration_seconds > .040001
                or len(words) - 1 not in _asr_boundary_word_indexes(current.sentence)
                or not 0 <= following.sentence.time_range.start_seconds - tail.time_range.end_seconds <= .1
                or _effective_word_gap_seconds(words[-2], tail) < DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds):
            continue
        source_text = _compact_text("".join(segment.text for segment in segments))
        if source_text.count(_compact_text(current.sentence.text)) != 1:
            continue
        entries[index] = _OwnedSentence(current.owner, _sentence_from_words(
            words[:-1], asr_boundary_word_indexes=tuple(
                edge for edge in current.sentence.asr_boundary_word_indexes if edge < len(words) - 1)))
        decisions.append(_cross_numbering_decision(
            segments, current, following.sentence, "duplicate_next_question_label_tail"))
    return entries, tuple(decisions)


def _remove_duplicate_option_label_heads(
    entries: list[_OwnedSentence],
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[list[_OwnedSentence], tuple[SentenceBoundaryDecision, ...]]:
    """Drop a weak standalone echo after independently established option labels."""
    source = _compact_text("".join(segment.text for segment in segments))
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    decisions = []
    removed = set()
    for i, (left, right) in enumerate(zip(entries, entries[1:])):
        digit = _compact_text(left.sentence.text)
        words = left.sentence.words
        right_words = right.sentence.words
        if (left.owner == right.owner or len(digit) != 1 or not digit.isdecimal()
                or len(words) != 1 or _compact_text(words[0].text) != digit
                or words[0].confidence != 0.0 or words[0].time_range.duration_seconds > .040001
                or not 0 <= right.sentence.time_range.start_seconds - left.sentence.time_range.end_seconds <= .1
                or not right_words or _compact_text(right_words[0].text) != digit
                or right_words[0].confidence is None or right_words[0].confidence <= 0):
            continue
        label = _leading_structural_number_and_body(right.sentence, analyzer)
        if not label or label[0] != int(digit) or len(label[1]) < config.numbering_region_min_body_characters:
            continue

        # Walk back through complete options, allowing separately aligned markers.
        cursor = i - 1
        next_start = left.sentence.time_range.start_seconds
        expected = label[0] - 1
        anchors = 0
        while cursor >= 0 and expected >= 1:
            previous = entries[cursor].sentence
            numbered = _leading_structural_number_and_body(previous, analyzer)
            if numbered and len(numbered[1]) >= config.numbering_region_min_body_characters:
                marker = previous
            elif (numbered is None and cursor > 0
                  and len(_compact_text(previous.text)) >= config.numbering_region_min_body_characters):
                marker = entries[cursor - 1].sentence
                numbered = _leading_number_and_body(marker.text)
                if not numbered or numbered[1] or not _can_attach_numbering_body(marker, previous, analyzer):
                    break
                cursor -= 1
            else:
                break
            if numbered[0] != expected or not 0 <= next_start - marker.time_range.start_seconds <= config.numbering_region_max_item_gap_seconds:
                break
            anchors += 1
            expected -= 1
            cursor -= 1
            next_start = marker.time_range.start_seconds
        if expected != 0 or anchors < config.numbering_region_min_sequence_length - 1:
            continue
        if source.count(digit + _compact_text(right.sentence.text)) != 1:
            continue
        removed.add(i)
        decisions.append(_cross_numbering_decision(
            segments, left, right.sentence, "duplicate_option_label_head"))
    return [entry for i, entry in enumerate(entries) if i not in removed], tuple(decisions)


def _question_label_audio_range(source_path, label, following_start):
    """Locate a single isolated burst enclosing the aligned suffix."""
    import numpy as np
    from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window

    origin = max(0., label.start_seconds - .9)
    stop = min(following_start, label.end_seconds + .6)
    samples = decode_audio_window(source_path, origin, stop)
    if samples is None or len(samples) < 160:
        return None
    frames = samples[:len(samples) // 160 * 160].reshape(-1, 160)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    ranges = []
    for level in (-45, -50, -55):
        edges = np.flatnonzero(np.diff(np.r_[False, rms >= 10 ** (level / 20), False]))
        bursts = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= 3]
        if len(bursts) != 1:
            return None
        a, b = bursts[0]
        start, end = origin + a * .01, origin + b * .01
        if (a < 8 or len(frames) - b < 8
                or not .12 <= label.start_seconds - start <= .65
                or not label.end_seconds <= end
                or end - start > 1.):
            return None
        ranges.append((start, end))
    if any(max(values) - min(values) > .03 for values in zip(*ranges)):
        return None
    return TimeRange(round(min(a for a, _ in ranges) - .04, 6),
                     round(max(b for _, b in ranges) + .04, 6))


def _restore_detached_question_labels(entries, segments, analyzer, source_path):
    """Relocate a weak digit separated from its isolated question-label suffix."""
    if source_path is None or not source_path.is_file():
        return ()
    decisions = []
    for i in range(len(entries) - 2):
        left, right, following = entries[i:i + 3]
        words = left.sentence.words
        suffix = right.sentence.words
        if (len(words) < 2 or len(suffix) != 1 or left.owner == right.owner
                or _compact_text(right.sentence.text) != "番" or suffix[0].text != "番"
                or not 2 <= right.sentence.time_range.start_seconds - left.sentence.time_range.end_seconds <= 20
                or not 0 <= following.sentence.time_range.start_seconds - right.sentence.time_range.end_seconds <= 2):
            continue
        digit = words[-1]
        if (len(digit.text) != 1 or not digit.text.isdecimal()
                or digit.confidence != 0.0 or digit.time_range.duration_seconds > .040001
                or len(words) - 1 not in _asr_boundary_word_indexes(left.sentence)):
            continue
        question = _sentence_from_words(
            words[:-1], asr_boundary_word_indexes=tuple(
                edge for edge in left.sentence.asr_boundary_word_indexes if edge < len(words) - 1))
        following_is_question = _classify_sentence_question(following.sentence, analyzer)
        following_analysis = analyzer.analyze(_compact_text(following.sentence.text))
        label_precedes_scene = _question_label_before_scene(
            f"{digit.text}番", following.sentence.text, following_analysis,
        )
        next_is_question_after_scene = False
        if label_precedes_scene and i + 3 < len(entries):
            next_sentence = entries[i + 3].sentence
            scene_to_question_gap = (
                next_sentence.time_range.start_seconds
                - following.sentence.time_range.end_seconds
            )
            next_is_question_after_scene = (
                0 <= scene_to_question_gap <= 2
                and _classify_sentence_question(next_sentence, analyzer)
            )
        if (not _classify_sentence_question(question, analyzer)
                or not (following_is_question or next_is_question_after_scene)):
            continue
        window = _question_label_audio_range(
            source_path, suffix[0].time_range, following.sentence.time_range.start_seconds)
        if window is None or window.start_seconds <= question.time_range.end_seconds:
            continue
        moved_digit = replace(digit, time_range=TimeRange(window.start_seconds, suffix[0].time_range.start_seconds))
        held_suffix = replace(suffix[0], time_range=TimeRange(suffix[0].time_range.start_seconds, window.end_seconds))
        entries[i] = _OwnedSentence(left.owner, question)
        entries[i + 1] = _OwnedSentence(right.owner, _sentence_from_words((moved_digit, held_suffix)))
        decisions.append(_cross_numbering_decision(
            segments, left, right.sentence, "detached_question_label_restored"))
    return tuple(decisions)


def _reattach_unaligned_compound_prefixes(segments, analyzer):
    """Repair a zero-confidence kanji stranded at the previous utterance."""
    entries = [
        _OwnedSentence(owner, sentence)
        for owner, segment in enumerate(segments)
        for sentence in segment.sentences
    ]
    decisions = []
    for i in range(len(entries) - 2, 0, -1):
        previous, fragment, body = entries[i - 1:i + 2]
        if len(fragment.sentence.words) != 1 or not body.sentence.words:
            continue
        prefix, = fragment.sentence.words
        first = body.sentence.words[0]
        if (
            not re.fullmatch(r"[一-鿿]", prefix.text)
            or prefix.confidence != 0.0
            or prefix.time_range.duration_seconds > .040001
            or not 0 <= prefix.time_range.start_seconds - previous.sentence.time_range.end_seconds <= .15
            or not 2 <= first.time_range.start_seconds - prefix.time_range.end_seconds <= 30
            or not re.match(r"[一-鿿]", first.text)
            or first.confidence is None or first.confidence < .7
        ):
            continue
        text = _compact_text(body.sentence.text)
        original = analyzer.analyze(text)
        joined = analyzer.analyze(prefix.text + text)
        if not (
            original and original[0].part_of_speech[:2] != ("名詞", "普通名詞")
            and joined and joined[0].part_of_speech[:2] == ("名詞", "普通名詞")
            and joined[0].surface == prefix.text + original[0].surface
            and [m.surface for m in joined[1:]] == [m.surface for m in original[1:]]
        ):
            continue
        # The early timestamp is unusable. Share the aligned onset until
        # downstream alignment can provide more precise character timing.
        onset = first.time_range.start_seconds
        repaired = replace(
            body.sentence,
            text=prefix.text + body.sentence.text,
            words=(replace(prefix, time_range=TimeRange(onset, onset)), *body.sentence.words),
            asr_boundary_word_indexes=tuple(edge + 1 for edge in body.sentence.asr_boundary_word_indexes),
        )
        entries[i + 1] = _OwnedSentence(body.owner, repaired)
        del entries[i]
        decisions.append(_cross_numbering_decision(
            segments, fragment, repaired, "unaligned_compound_prefix_reattached",
        ))
    return (_rebuild_owned_segments(entries) if decisions else segments), tuple(decisions)


def _exam_heading(text):
    return re.fullmatch(r"([1-9][0-9]*|一)番", _compact_text(text).rstrip("。"))


def _is_exam_scene(text):
    text = _compact_text(text).rstrip("。")
    return "が" in text and text.endswith((
        "話しています", "インタビューしています", "インタビューをしています",
        "挨拶をしています",
    ))


def _split_exam_heading(entry, *, replies):
    sentence = entry.sentence
    match = re.match(r"(?:[1-9][0-9]*|一)番[、。]?", _compact_text(sentence.text))
    if not match:
        return (entry,)
    text = _compact_text(sentence.text)
    tail = text[match.end():]
    prescribed_intro = _is_exam_scene(tail) or tail.startswith(("問題用紙", "まず話を聞いてください"))
    if not prescribed_intro and not replies:
        return (entry,)
    size = 0
    for edge, word in enumerate(sentence.words, 1):
        size += len(_compact_text(word.text))
        if size == match.end() and edge < len(sentence.words):
            if not prescribed_intro and (
                re.match(r"(?:目|線|地|台|組|号|出口|[のにをがではともへ])", tail)
                or _effective_word_gap_seconds(word, sentence.words[edge]) < .45
            ):
                return (entry,)
            return (
                _OwnedSentence(entry.owner, _sentence_from_words(sentence.words[:edge])),
                _OwnedSentence(entry.owner, _sentence_from_words(sentence.words[edge:])),
            )
    return (entry,)


def _join_exam_label_fragments(entries, segments, source_path, replies):
    """Reassociate an early, unaligned prefix with the spoken label."""
    decisions = []
    for i in range(len(entries) - 1, 0, -1):
        left, right = entries[i - 1:i + 1]
        words = left.sentence.words
        if not words or not right.sentence.words:
            continue
        prefix = words[-1]
        suffix = _compact_text(right.sentence.text)
        is_heading = suffix == "番" and prefix.text.isdecimal()
        is_question = prefix.text == "質" and re.match(r"問[1-9][0-9]*[^0-9]", suffix)
        if not (is_heading or is_question) or prefix.confidence != 0.0:
            continue
        gap = right.sentence.time_range.start_seconds - prefix.time_range.end_seconds
        if prefix.time_range.duration_seconds > .040001 or not 2 <= gap <= 20:
            continue
        following = entries[i + 1].sentence if i + 1 < len(entries) else None
        if is_heading and (following is None or not (replies or _is_exam_scene(following.text))):
            continue
        onset = right.sentence.words[0].time_range
        limit = (following.time_range.start_seconds if is_heading
                 else right.sentence.time_range.end_seconds)
        window = _question_label_audio_range(source_path, onset, limit) if source_path.is_file() else None
        # A weak prefix supplies spelling only. Use the aligned suffix as the
        # timing anchor when its burst cannot be isolated from nearby speech.
        start = window.start_seconds if window else onset.start_seconds
        moved = replace(prefix, time_range=TimeRange(start, onset.start_seconds))
        joined_words = (moved, *right.sentence.words)
        if window and is_heading:
            joined_words = (moved, replace(joined_words[1], time_range=TimeRange(
                onset.start_seconds, window.end_seconds,
            )))
        joined = Sentence(
            text=prefix.text + right.sentence.text,
            time_range=TimeRange(start, joined_words[-1].time_range.end_seconds),
            words=joined_words,
            is_question=right.sentence.is_question,
            asr_boundary_word_indexes=tuple(i + 1 for i in right.sentence.asr_boundary_word_indexes),
        )
        decisions.append(_cross_numbering_decision(segments, left, joined, "exam_label_prefix_restored"))
        entries[i] = _OwnedSentence(right.owner, joined)
        if len(words) == 1:
            del entries[i - 1]
        else:
            entries[i - 1] = _OwnedSentence(left.owner, _sentence_from_words(
                words[:-1], is_question=left.sentence.is_question,
                asr_boundary_word_indexes=tuple(
                    edge for edge in left.sentence.asr_boundary_word_indexes
                    if edge < len(words) - 1
                ),
            ))
    return decisions


def _exam_marker_before(source_path, floor, onset):
    """Locate a short isolated burst in the pause before an aligned body."""
    import numpy as np
    from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window

    start = max(floor, onset - 2.5)
    if onset - start < .5 or not source_path.is_file():
        return None
    samples = decode_audio_window(source_path, start, onset)
    if samples is None or len(samples) < 160:
        return None
    frames = samples[:len(samples) // 160 * 160].reshape(-1, 160)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    edges = np.flatnonzero(np.diff(np.r_[False, rms >= 10 ** (-45 / 20), False]))
    bursts = []
    for left, right in zip(edges[::2], edges[1::2]):
        if bursts and left - bursts[-1][1] <= 4:
            bursts[-1] = (bursts[-1][0], right)
        else:
            bursts.append((left, right))
    candidates = [(a, b) for a, b in bursts if a >= 4 and 12 <= b - a <= 85
                  and len(frames) - b >= 15]
    if len(candidates) != 1:
        return None
    a, b = candidates[0]
    return TimeRange(round(start + a * .01 - .03, 6), round(start + b * .01 + .04, 6))


def _mark_exam_option(marker, body):
    return replace(
        body,
        text=marker.text + body.text,
        time_range=TimeRange(marker.time_range.start_seconds, body.time_range.end_seconds),
        words=(marker, *body.words),
        asr_boundary_word_indexes=(1, *(edge + 1 for edge in body.asr_boundary_word_indexes)),
        learning_words=(),
    )


def _parse_exam_options(entries, count, *, infer_missing, source_path, analyzer):
    """Parse a bounded block with exactly the declared number of choices."""
    result = []
    anchors = 0
    index = 0
    for value in range(1, count + 1):
        if index >= len(entries):
            return None
        entry = entries[index]
        sentence = entry.sentence
        number = _leading_number_and_body(sentence.text)
        marker = None
        if number is not None:
            if number[0] != value or _leading_structural_number_and_body(sentence, analyzer) is None:
                return None
            anchors += 1
            if not number[1] and len(sentence.words) == 1:
                marker = sentence.words[0]
                index += 1
        elif infer_missing:
            onset = sentence.time_range.start_seconds
            marker = Word(str(value), TimeRange(onset, onset), confidence=0.0)
        elif (re.fullmatch(r"[ァ-ヶー]+", _compact_text(sentence.text))
              and sentence.time_range.duration_seconds <= .5
              and 2 * sum(word.confidence == 0.0 for word in sentence.words) >= len(sentence.words)):
            # A short, predominantly unaligned ASR fragment in a marker slot.
            marker = Word(str(value), sentence.time_range, confidence=0.0)
            index += 1
        else:
            return None
        if index >= len(entries):
            return None
        body = entries[index]
        if marker is not None:
            if (not body.sentence.words or _leading_number_and_body(body.sentence.text)
                    or len(_compact_text(body.sentence.text)) < 3
                    or not 0 <= body.sentence.time_range.start_seconds - marker.time_range.end_seconds <= 4):
                return None
            if value > 1 and marker.confidence == 0.0:
                previous_end = result[-1].sentence.time_range.end_seconds
                onset = body.sentence.time_range.start_seconds
                if infer_missing and not 2 <= onset - previous_end <= 10:
                    return None
                window = _exam_marker_before(source_path, previous_end, onset)
                if window is not None:
                    marker = replace(marker, time_range=window)
            body = _OwnedSentence(body.owner, _mark_exam_option(marker, body.sentence))
        result.append(body)
        index += 1
    if index != len(entries) or anchors < (1 if infer_missing else count - 1):
        return None
    return result


def _resolve_exam_options(entries, segments, count, *, replies, source_path, analyzer):
    headings = [i for i, entry in enumerate(entries) if _exam_heading(entry.sentence.text)]
    if replies:
        starts = headings
        ends = headings[1:] + [len(entries)]
    else:
        scenes = [i for i, entry in enumerate(entries) if _is_exam_scene(entry.sentence.text)]
        ends_at = sorted(set(headings + scenes))
        starts = [i for i, entry in enumerate(entries)
                  if entry.sentence.is_question and i + 1 < len(entries)
                  and _leading_number_and_body(entries[i + 1].sentence.text)
                  and _leading_number_and_body(entries[i + 1].sentence.text)[0] == 1]
        ends = [next((end for end in ends_at if end > i), len(entries)) for i in starts]
    decisions = []
    for start, stop in reversed(tuple(zip(starts, ends))):
        if replies:
            if stop <= start + 2:
                continue
            start += 1
        leader = entries[start]
        choices = entries[start + 1:stop]
        trailing_marker = replies and leader.sentence.words and leader.sentence.words[-1].text == "1"
        if trailing_marker:
            words = leader.sentence.words
            if len(words) < 2 or len(words) - 1 not in leader.sentence.asr_boundary_word_indexes:
                continue
            choices = [_OwnedSentence(leader.owner, _sentence_from_words(words[-1:])), *choices]
        repaired = _parse_exam_options(
            choices, count, infer_missing=not replies, source_path=source_path, analyzer=analyzer,
        )
        if repaired is None:
            continue
        if trailing_marker:
            entries[start] = _OwnedSentence(leader.owner, _sentence_from_words(
                leader.sentence.words[:-1], is_question=leader.sentence.is_question,
            ))
        if trailing_marker or repaired != choices:
            decisions.append(_cross_numbering_decision(
                segments, leader, repaired[0].sentence, "exam_option_block_reconstructed",
            ))
            entries[start + 1:stop] = repaired
    return decisions


def _restore_exam_scene_labels(entries, segments, count, source_path):
    """Insert scene headings only between validated spoken-option blocks."""
    decisions = []
    previous = None
    insertions = []
    for i, entry in enumerate(entries):
        heading = _exam_heading(entry.sentence.text)
        if heading:
            previous = 1 if heading[1] == "一" else int(heading[1])
            continue
        if (previous is None or i < count or not _is_exam_scene(entry.sentence.text)
                or _exam_heading(entries[i - 1].sentence.text)):
            continue
        if any(
            not (number := _leading_number_and_body(option.sentence.text))
            or number[0] != value or not number[1]
            for value, option in enumerate(entries[i - count:i], 1)
        ):
            continue
        onset = entry.sentence.time_range.start_seconds
        window = _exam_marker_before(source_path, entries[i - 1].sentence.time_range.end_seconds, onset)
        if window is None:
            continue
        previous += 1
        label = _sentence_from_words((Word(f"{previous}番", window, confidence=0.0),))
        decisions.append(_cross_numbering_decision(
            segments, entry, label, "exam_scene_heading_inferred",
        ))
        insertions.append((i, _OwnedSentence(entry.owner, label)))
    for index, label in reversed(insertions):
        entries.insert(index, label)
    return entries, decisions


def _resolve_exam_numbering(segments, source_path, analyzer):
    entries = [_OwnedSentence(owner, sentence)
               for owner, segment in enumerate(segments) for sentence in segment.sentences]
    sections = [i for i, entry in enumerate(entries)
                if re.fullmatch(r"問題[1-9][0-9]*", _compact_text(entry.sentence.text))]
    decisions = []
    for start, stop in reversed(tuple(zip(sections, sections[1:] + [len(entries)]))):
        section = entries[start:stop]
        instructions = "".join(_compact_text(entry.sentence.text) for entry in section[:8])
        if "問題用紙" not in instructions:
            continue
        replies = "それに対する返事" in instructions
        spoken_options = "質問と選択肢を聞いて" in instructions
        count = re.search(r"1から([2-4])の中から", instructions)
        section = [part for entry in section for part in _split_exam_heading(entry, replies=replies)]
        decisions.extend(_join_exam_label_fragments(section, segments, source_path, replies))
        if count and (replies or spoken_options):
            option_count = int(count[1])
            decisions.extend(_resolve_exam_options(
                section, segments, option_count, replies=replies, source_path=source_path, analyzer=analyzer,
            ))
            if spoken_options and not replies:
                section, inferred = _restore_exam_scene_labels(section, segments, option_count, source_path)
                decisions.extend(inferred)
        entries[start:stop] = section
    return (_rebuild_owned_segments(entries) if sections else segments), decisions


def _merge_cross_sentence_quantities(
    entries: list[_OwnedSentence],
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[list[_OwnedSentence], tuple[SentenceBoundaryDecision, ...]]:
    decisions: list[SentenceBoundaryDecision] = []
    index = 0
    while index + 1 < len(entries):
        left = entries[index]
        right = entries[index + 1]
        numbered = _leading_number_and_body(left.sentence.text)
        gap_seconds = (
            right.sentence.time_range.start_seconds
            - left.sentence.time_range.end_seconds
        )
        if (
            numbered is None
            or numbered[1]
            or len(left.sentence.words) != 1
            or not right.sentence.words
            or gap_seconds
            > DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
        ):
            index += 1
            continue

        combined_words = (*left.sentence.words, *right.sentence.words)
        if not _number_has_lexical_host(combined_words, 0, analyzer):
            index += 1
            continue

        decisions.append(
            _cross_numbering_decision(
                segments,
                left,
                right.sentence,
                "cross_sentence_quantity_unit",
            )
        )
        entries[index] = _OwnedSentence(
            left.owner,
            _join_numbering_sentences(left.sentence, right.sentence),
        )
        del entries[index + 1]
    return entries, tuple(decisions)


def _ambiguous_number_host(sentence, word_index, analyzer):
    """A number can make an ordinary item-opening noun look like a suffix.

    Only sequence confirmation may override this ambiguity; fused numeric nouns
    and words still acting as counters without the number remain protected.
    """
    words = sentence.words
    number = _compact_text(_word_text(words[word_index]))
    tail = _compact_text(_words_text(words[word_index:]))
    host = _number_host_morpheme(analyzer.analyze(tail), number)
    if host is None or host.surface.startswith(number):
        return False
    body = analyzer.analyze(tail[len(number):])
    return bool(body and body[0].surface == host.surface
                and body[0].part_of_speech[:3] == ("名詞", "普通名詞", "一般")
                and not _is_quantity_host(body[0]))


def _split_confirmed_embedded_numbering(
    entries: list[_OwnedSentence],
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[list[_OwnedSentence], tuple[SentenceBoundaryDecision, ...]]:
    candidates = tuple(
        _EmbeddedNumberingCandidate(
            entry_index,
            word_index,
            candidate.value,
            candidate.start_seconds,
        )
        for entry_index, entry in enumerate(entries)
        for word_index, word in enumerate(entry.sentence.words)
        if (
            candidate := _numbering_candidate(
                entry.sentence.words,
                word_index,
                word,
                analyzer,
                _asr_boundary_word_indexes(entry.sentence),
            )
        ) is not None
        and (not candidate.has_lexical_host
             or (word_index == 0 and _ambiguous_number_host(entry.sentence, word_index, analyzer)))
    )
    ambiguous = {(item.entry_index, item.word_index) for item in candidates
                 if _number_has_lexical_host(entries[item.entry_index].sentence.words,
                                             item.word_index, analyzer,
                                             _asr_boundary_word_indexes(entries[item.entry_index].sentence))}
    confirmed: set[tuple[int, int]] = set()
    run: list[_EmbeddedNumberingCandidate] = []
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    for item in (*candidates, None):
        continues = bool(
            item is not None
            and run
            and item.value == run[-1].value + 1
            and item.start_seconds - run[-1].start_seconds
            <= config.numbering_region_max_item_gap_seconds
            and len(_text_between_numbering_candidates(entries, run[-1], item))
            >= config.numbering_region_min_body_characters
        )
        if item is not None and (not run or continues):
            run.append(item)
            continue
        if (len(run) >= config.numbering_region_min_sequence_length and run[0].value == 1
                and sum((c.entry_index, c.word_index) not in ambiguous for c in run)
                >= config.numbering_region_min_sequence_length - 1):
            confirmed.update(
                (candidate.entry_index, candidate.word_index)
                for candidate in run
                if candidate.word_index > 0
            )
        run = [item] if item is not None else []

    decisions: list[SentenceBoundaryDecision] = []
    for entry_index, word_index in sorted(confirmed, reverse=True):
        entry = entries[entry_index]
        prefix = entry.sentence.words[:word_index]
        remainder = entry.sentence.words[word_index:]
        if not prefix or not remainder:
            continue
        if entry_index > 0 and _can_move_numbering_prefix(
            entries[entry_index - 1].sentence,
            entry.sentence,
            word_index,
            analyzer,
        ):
            previous = entries[entry_index - 1]
            decisions.append(
                _cross_numbering_decision(
                    segments,
                    previous,
                    _sentence_from_words(remainder),
                    "cross_asr_numbering_prefix",
                )
            )
            entries[entry_index - 1] = _OwnedSentence(
                previous.owner,
                _join_numbering_sentences(
                    previous.sentence,
                    _sentence_from_words(prefix),
                ),
            )
            entries[entry_index] = _OwnedSentence(
                entry.owner,
                _sentence_from_words(remainder),
            )
            continue
        entries[entry_index : entry_index + 1] = (
            _OwnedSentence(entry.owner, _sentence_from_words(prefix)),
            _OwnedSentence(entry.owner, _sentence_from_words(remainder)),
        )
    decisions.reverse()
    return entries, tuple(decisions)


def _text_between_numbering_candidates(
    entries: list[_OwnedSentence],
    left: _EmbeddedNumberingCandidate,
    right: _EmbeddedNumberingCandidate,
) -> str:
    if left.entry_index == right.entry_index:
        words = entries[left.entry_index].sentence.words[
            left.word_index + 1 : right.word_index
        ]
        return _compact_text(_words_text(words))
    parts = [
        _words_text(
            entries[left.entry_index].sentence.words[left.word_index + 1 :]
        )
    ]
    parts.extend(
        entries[index].sentence.text
        for index in range(left.entry_index + 1, right.entry_index)
    )
    parts.append(
        _words_text(entries[right.entry_index].sentence.words[: right.word_index])
    )
    return _compact_text("".join(parts))


def _attach_confirmed_numbering_bodies(
    entries: list[_OwnedSentence],
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[list[_OwnedSentence], tuple[SentenceBoundaryDecision, ...]]:
    candidates: list[tuple[int, int, bool]] = []
    index = 0
    while index < len(entries):
        numbered = _leading_structural_number_and_body(
            entries[index].sentence,
            analyzer,
        )
        if numbered is None:
            index += 1
            continue
        value, body = numbered
        standalone = not body
        candidates.append((index, value, standalone))
        has_separate_body = bool(
            standalone
            and index + 1 < len(entries)
            and _leading_number_and_body(entries[index + 1].sentence.text) is None
        )
        index += 2 if has_separate_body else 1

    confirmed_indexes: set[int] = set()
    run: list[tuple[int, int, bool]] = []
    for item in (*candidates, None):
        if item is not None and (not run or item[1] == run[-1][1] + 1):
            run.append(item)
            continue
        if (
            len(run)
            >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length
            and run[0][1] == 1
            and sum(not _number_has_lexical_host(entries[i].sentence.words, 0, analyzer)
                    for i, _value, _standalone in run)
            >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.numbering_region_min_sequence_length - 1
        ):
            confirmed_indexes.update(
                candidate_index
                for candidate_index, _value, standalone in run
                if standalone
            )
        run = [item] if item is not None else []

    decisions: list[SentenceBoundaryDecision] = []
    for candidate_index in sorted(confirmed_indexes, reverse=True):
        if candidate_index + 1 >= len(entries):
            continue
        number = entries[candidate_index]
        body = entries[candidate_index + 1]
        if not _can_attach_numbering_body(number.sentence, body.sentence, analyzer):
            continue
        entries[candidate_index] = _OwnedSentence(
            number.owner,
            _join_numbering_sentences(number.sentence, body.sentence),
        )
        decisions.append(
            _cross_numbering_decision(
                segments,
                number,
                body.sentence,
                "cross_asr_numbering_body",
            )
        )
        del entries[candidate_index + 1]
    decisions.reverse()
    return entries, tuple(decisions)


def _leading_number_and_body(text: str) -> tuple[int, str] | None:
    normalized = _compact_text(text)
    end = 0
    while end < len(normalized) and normalized[end].isdecimal():
        end += 1
    if end == 0:
        return None
    body = normalized[end:]
    while body and unicodedata.category(body[0]).startswith("P"):
        body = body[1:]
    return int(normalized[:end]), body


def _leading_structural_number_and_body(
    sentence: Sentence,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[int, str] | None:
    if not sentence.words:
        return None
    numbered = _leading_number_and_body(sentence.text)
    if numbered is None:
        return None
    number_text = str(numbered[0])
    host = _number_host_morpheme(
        analyzer.analyze(_compact_text(sentence.text)),
        number_text,
    )
    if (host is not None and _is_quantity_host(host)
            and not _ambiguous_number_host(sentence, 0, analyzer)):
        return None
    return numbered


def _can_attach_numbering_body(
    number: Sentence,
    body: Sentence,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    if (
        not body.words
        or _leading_number_and_body(body.text) is not None
        or body.time_range.start_seconds - number.time_range.end_seconds
        > config.numbering_region_max_item_gap_seconds
    ):
        return False
    analysis = analyzer.analyze(_compact_text(body.text))
    return bool(
        analysis
        and not _starts_with_functional_fragment(analysis[0])
        and not _starts_with_unfinished_conjunction(analysis)
    )


def _embedded_expected_number_index(
    words: tuple[Word, ...],
    expected: int,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> int | None:
    for index, word in enumerate(words[1:], start=1):
        candidate = _numbering_candidate(words, index, word, analyzer)
        if candidate is not None and candidate.value == expected:
            return index
    return None


def _can_move_numbering_prefix(
    previous: Sentence,
    current: Sentence,
    number_index: int,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    prefix_words = current.words[:number_index]
    remainder_words = current.words[number_index:]
    if not prefix_words or not remainder_words:
        return False
    prefix = analyzer.analyze(_compact_text(_words_text(prefix_words)))
    left = analyzer.analyze(_compact_text(previous.text))
    remainder = analyzer.analyze(_compact_text(_words_text(remainder_words)))
    if not left or not prefix or not remainder:
        return False
    if not (
        _crosses_adnominal_dependency(left[-1], prefix[0])
        or _forms_contextual_adnominal_dependency(
            previous.text,
            _words_text(prefix_words),
            analyzer,
        )
    ):
        return False
    combined = analyzer.analyze(
        _compact_text(f"{previous.text}{_words_text(prefix_words)}")
    )
    return bool(
        combined
        and _is_valid_prefix_partition(combined, remainder)
        and _leading_number_and_body(_words_text(remainder_words)) is not None
    )


def _forms_contextual_adnominal_dependency(
    left_text: str,
    prefix_text: str,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    left = analyzer.analyze(_compact_text(left_text))
    combined = analyzer.analyze(_compact_text(f"{left_text}{prefix_text}"))
    if not left or not combined:
        return False
    boundary = len(_compact_text(left_text))
    cursor = 0
    contextual_left: JapaneseMorpheme | None = None
    contextual_right: JapaneseMorpheme | None = None
    for index, morpheme in enumerate(combined):
        cursor += len(morpheme.surface)
        if cursor == boundary:
            contextual_left = morpheme
            if index + 1 < len(combined):
                contextual_right = combined[index + 1]
            break
        if cursor > boundary:
            return False
    # A nominal head may begin with one or more morphological prefixes.
    # Require the joint dependency parse to attach the modifier to that head;
    # the prefix alone is not evidence that two utterances belong together.
    if contextual_left is not None and contextual_right is not None and contextual_right.part_of_speech[:1] == ("接頭辞",):
        remaining = combined[index + 1:]
        head = next((m for m in remaining if m.part_of_speech[:1] != ("接頭辞",)), None)
        if (head is not None and _is_adnominal_host(head)
                and contextual_left.part_of_speech[:2] == ("形容詞", "一般")
                and contextual_left.dictionary_form == left[-1].dictionary_form
                and "連体形" in contextual_left.conjugation_form
                and "連体形" not in left[-1].conjugation_form):
            tokens = _sentence_dependencies(_compact_text(f"{left_text}{prefix_text}"))
            modifier = next((t for t in tokens if t.end == boundary), None)
            head_start = boundary + sum(len(m.surface) for m in remaining[:remaining.index(head)])
            return bool(modifier and modifier.relation in {"acl", "amod"}
                        and modifier.head_start == head_start
                        and any(t.start == modifier.head_start and t.part_of_speech in {"NOUN", "PROPN"}
                                for t in tokens))
    return bool(
        contextual_left is not None
        and contextual_right is not None
        and contextual_right.part_of_speech
        and _is_adnominal_host(contextual_right)
        and contextual_left.dictionary_form == left[-1].dictionary_form
        and contextual_left.conjugation_type
        not in {"助動詞-ダ", "助動詞-デス"}
        and "連体形" in contextual_left.conjugation_form
        and "連体形" not in left[-1].conjugation_form
    )


def _is_adnominal_host(morpheme: JapaneseMorpheme) -> bool:
    if not morpheme.part_of_speech:
        return False
    major = morpheme.part_of_speech[0]
    if major in {"名詞", "代名詞"}:
        return True
    return bool(
        major == "形状詞"
        and len(morpheme.part_of_speech) > 1
        and morpheme.part_of_speech[1] == "助動詞語幹"
    )


def _join_numbering_sentences(left: Sentence, right: Sentence) -> Sentence:
    return Sentence(
        text=f"{left.text}{right.text}",
        time_range=TimeRange(
            left.time_range.start_seconds,
            right.time_range.end_seconds,
        ),
        words=(*left.words, *right.words),
        is_question=left.is_question,
        asr_boundary_word_indexes=(
            *left.asr_boundary_word_indexes,
            len(left.words),
            *(len(left.words) + item for item in right.asr_boundary_word_indexes),
        ),
    )


def _cross_numbering_decision(
    segments: tuple[Segment, ...],
    owned: _OwnedSentence,
    right: Sentence,
    reason: str,
) -> SentenceBoundaryDecision:
    left = owned.sentence
    return SentenceBoundaryDecision(
        segment_position=segments[owned.owner].position,
        sentence_index=0,
        word_index=max(len(left.words) - 1, 0),
        gap_seconds=max(
            right.time_range.start_seconds - left.time_range.end_seconds,
            0.0,
        ),
        reason=reason,
        left_text=left.text,
        right_text=right.text,
    )


def _rebuild_owned_segments(
    entries: list[_OwnedSentence],
) -> tuple[Segment, ...]:
    grouped: list[tuple[int, list[Sentence]]] = []
    for entry in entries:
        if grouped and grouped[-1][0] == entry.owner:
            grouped[-1][1].append(entry.sentence)
        else:
            grouped.append((entry.owner, [entry.sentence]))
    return tuple(
        Segment(
            position=position,
            text="".join(item.text for item in sentences),
            time_range=TimeRange(
                sentences[0].time_range.start_seconds,
                sentences[-1].time_range.end_seconds,
            ),
            sentences=tuple(sentences),
        )
        for position, (_owner, sentences) in enumerate(grouped)
    )


def _is_extended_alignment_word(word: Word) -> bool:
    text = _word_text(word)
    duration = word.time_range.duration_seconds
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    return (
        duration >= config.extended_word_duration_seconds
        and duration / max(len(text), 1)
        >= config.extended_word_seconds_per_character
    )


def _has_question_boundary_evidence(
    words: tuple[Word, ...],
    chunk_start: int,
    word_index: int,
    sentence_final_suffixes: tuple[str, ...],
) -> bool:
    preceding_clause = _words_text(words[chunk_start:word_index])
    return (
        word_index + 1 < len(words)
        and _effective_word_gap_seconds(words[word_index], words[word_index + 1])
        >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds
        and _looks_sentence_final(preceding_clause, sentence_final_suffixes)
    )


def _trim_extended_boundary_word(words: tuple[Word, ...]) -> tuple[Word, ...]:
    """Exclude alignment-held trailing silence from a sentence boundary word."""
    last = words[-1]
    text = _word_text(last)
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    maximum_duration = max(
        len(text),
        1,
    ) * config.max_aligned_word_seconds_per_character
    if last.time_range.duration_seconds <= maximum_duration:
        return words

    return (
        *words[:-1],
        Word(
            text=last.text,
            time_range=TimeRange(
                last.time_range.start_seconds,
                last.time_range.start_seconds + maximum_duration,
            ),
            confidence=last.confidence,
        ),
    )


def _starts_response_in_context(left, right, analyzer):
    """True when ``right`` opens with a response word that is one in context.

    A spelling match is not enough: 「腫れて|はいません」 begins with 「はい」, but
    in the joined text は is the topic particle of ては+いません. Judging the
    response role on the joined text also keeps this reason from lifting the
    predicate-chain protection in ``_boundary_reason``.
    """
    response = next((r for r in _RESPONSE_STARTS if right.startswith(r)), None)
    return response is not None and _independent_response_at(
        left + right, len(left), response, analyzer,
    )


def _speaker_turn_candidate_reason(
    words: tuple[Word, ...],
    chunk_start: int,
    word_index: int,
    is_asr_boundary: bool,
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> str | None:
    if analyzer is None:
        return None
    left_text = _words_text(words[chunk_start : word_index + 1])
    right_text = _words_text(words[word_index + 1 :])
    if not left_text or not right_text:
        return None
    left = analyzer.analyze(_compact_text(left_text))
    right = analyzer.analyze(_compact_text(right_text))
    if not left or not right:
        return None
    combined_text = _compact_text(f"{left_text}{right_text}")
    if not _has_morpheme_boundary_at(
        combined_text,
        len(_compact_text(left_text)),
        analyzer,
    ):
        return None

    normalized_right = _compact_text(right_text)
    if _starts_response_in_context(
        _compact_text(left_text), normalized_right, analyzer,
    ):
        return "independent_response_start"
    if _is_short_response(left_text, left) and _starts_independent_clause(right):
        return "response_handoff"

    gap_seconds = _effective_word_gap_seconds(
        words[word_index],
        words[word_index + 1],
    )
    if (
        _is_interrogative_clause(left)
        and (
            _starts_independent_clause(right)
            or _looks_like_short_asr_response(
                words[word_index + 1 :],
                right,
                gap_seconds,
                is_asr_boundary,
            )
        )
        and (is_asr_boundary or gap_seconds >= 0.3)
    ):
        return "question_answer_transition"
    if (
        gap_seconds >= 0.6
        and _starts_independent_clause(right)
    ):
        return "pause_supported_turn"
    return None


def _speaker_turn_supports_sentence_boundary(
    left_text: str,
    right_text: str,
    reason: str,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    left = analyzer.analyze(_compact_text(left_text))
    right = analyzer.analyze(_compact_text(right_text))
    if not left or not right:
        return False
    has_dependency = _has_cross_boundary_morphological_dependency(
        left_text,
        right_text,
        analyzer,
    )
    if reason == "response_handoff":
        return bool(
            _is_short_response(left_text, left)
            and _starts_topic_restart(right_text, right)
            and _is_complete_clause(right)
        )
    if reason == "question_answer_transition":
        return bool(
            not has_dependency
            and (
                _starts_independent_clause(right)
                or _is_short_terminal_response_analysis(right)
            )
        )
    if not _starts_independent_clause(right):
        return False
    if reason == "independent_response_start":
        return bool(
            not has_dependency
            and (
                _is_complete_clause(left)
                or _compact_text(left_text).endswith(_ELLIPTICAL_TURN_ENDS)
            )
        )
    if reason == "pause_supported_turn":
        left_last = left[-1]
        is_terminal_particle = bool(
            len(left_last.part_of_speech) > 1
            and left_last.part_of_speech[0] == "助詞"
            and left_last.part_of_speech[1] == "終助詞"
        )
        return bool(
            is_terminal_particle
            or _compact_text(left_text).endswith(_ELLIPTICAL_TURN_ENDS)
        )
    return False


def _looks_like_short_asr_response(
    words: tuple[Word, ...],
    analyzed: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
    is_asr_boundary: bool,
) -> bool:
    if not words or not is_asr_boundary or gap_seconds < 0.3:
        return False
    text = _words_text(words)
    duration = words[-1].time_range.end_seconds - words[0].time_range.start_seconds
    return bool(
        len(_compact_text(text)) <= 8
        and duration <= 1.5
        and _is_short_terminal_response_analysis(analyzed)
    )


def _is_short_terminal_response_analysis(
    analyzed: tuple[JapaneseMorpheme, ...],
) -> bool:
    if len(analyzed) < 2:
        return False
    last = analyzed[-1]
    return bool(
        last.part_of_speech[:2] == ("助詞", "終助詞")
        and any(
            item.part_of_speech
            and item.part_of_speech[0] in {"感動詞", "助動詞", "代名詞", "名詞"}
            for item in analyzed[:-1]
        )
    )


def _is_short_response(
    text: str,
    analyzed: tuple[JapaneseMorpheme, ...],
) -> bool:
    normalized = _compact_text(text)
    del analyzed
    return normalized in _SHORT_RESPONSE_UTTERANCES


def _starts_topic_restart(
    text: str,
    analyzed: tuple[JapaneseMorpheme, ...],
) -> bool:
    normalized = _compact_text(text)
    if (
        not analyzed
        or not analyzed[0].part_of_speech
        or analyzed[0].part_of_speech[0] != "接続詞"
    ):
        return False
    if normalized.startswith(f"{analyzed[0].surface}、"):
        return True
    following = next(
        (
            morpheme
            for morpheme in analyzed[1:]
            if not (
                morpheme.part_of_speech
                and morpheme.part_of_speech[0] == "補助記号"
            )
        ),
        None,
    )
    return bool(
        following
        and following.part_of_speech
        and following.part_of_speech[0] in {"副詞", "感動詞"}
    )


def _has_high_confidence_clause_restart(
    left_text: str,
    right_text: str,
    analyzer: JapaneseMorphologicalAnalyzer,
    sentence_final_suffixes: tuple[str, ...],
) -> bool:
    left = analyzer.analyze(_compact_text(left_text))
    right = analyzer.analyze(_compact_text(right_text))
    if not left or not right or not _starts_independent_clause(right):
        return False

    left_last = left[-1]
    is_terminal_particle = bool(
        len(left_last.part_of_speech) > 1
        and left_last.part_of_speech[0] == "助詞"
        and left_last.part_of_speech[1] == "終助詞"
    )
    is_terminal_auxiliary = bool(
        left_last.part_of_speech
        and left_last.part_of_speech[0] == "助動詞"
        and any(
            form in left_last.conjugation_form
            for form in ("終止形", "意志推量形")
        )
    )
    if _looks_sentence_final(left_text, sentence_final_suffixes) or is_terminal_particle:
        return True
    return bool(
        is_terminal_auxiliary
        and not _forms_contextual_adnominal_dependency(
            left_text,
            right_text,
            analyzer,
        )
    )


def _looks_sentence_final(text: str, suffixes: tuple[str, ...]) -> bool:
    normalized = _trim_closing_quotes(_compact_text(text))
    if not normalized:
        return False

    return any(normalized.endswith(suffix) for suffix in suffixes)


def _ends_with_terminal_mark(text: str, terminal_marks: tuple[str, ...]) -> bool:
    normalized = _trim_closing_quotes(_compact_text(text))
    if not normalized:
        return False

    return normalized.endswith(terminal_marks)


def _ends_with_question_mark(text: str) -> bool:
    normalized = _trim_closing_quotes(_compact_text(text))
    return normalized.endswith(("?", "？"))


def _trim_closing_quotes(text: str) -> str:
    normalized = text
    while normalized and normalized[-1] in _CLOSING_QUOTES:
        normalized = normalized[:-1]
    return normalized


def _compact_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(
        character for character in normalized.strip() if not character.isspace()
    )


def _is_ordered_subsequence(source: str, output: str) -> bool:
    output_index = 0
    for character in source:
        output_index = output.find(character, output_index)
        if output_index < 0:
            return False
        output_index += 1
    return True


def _starts_with_sentence_final_particle(text: str) -> bool:
    normalized = _compact_text(text)
    return bool(normalized) and normalized[0] in _SENTENCE_FINAL_PARTICLES


def _starts_with_dependent_continuation(text: str) -> bool:
    normalized = _compact_text(text)
    return normalized.startswith(
        DEFAULT_SENTENCE_BOUNDARY_CONFIG.dependent_continuation_prefixes
    )


def _reattach_syntactic_prefixes(
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> tuple[Segment, ...]:
    """Move a grammatically dependent ASR prefix back to the preceding segment."""
    if analyzer is None:
        return segments

    adjusted = list(segments)
    for index in range(1, len(adjusted)):
        previous = adjusted[index - 1]
        current = adjusted[index]
        if not previous.sentences or not current.sentences:
            continue
        left = previous.sentences[-1]
        right = current.sentences[0]
        if not right.words:
            continue
        boundary_gap = right.time_range.start_seconds - left.time_range.end_seconds
        if (
            boundary_gap < 0
            or boundary_gap > DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds
            or _ends_with_terminal_mark(left.text, ("。", "？", "！", "?", "!"))
        ):
            continue

        prefix_count = _prefix_before_reliable_pause(right.words)
        if prefix_count <= 0 or prefix_count >= len(right.words):
            continue
        prefix_words = right.words[:prefix_count]
        if not _is_morphological_continuation(
            left.text,
            _words_text(prefix_words),
            analyzer,
        ):
            continue

        remaining_words = right.words[prefix_count:]
        attached_analysis = analyzer.analyze(
            _compact_text(f"{left.text}{_words_text(prefix_words)}")
        )
        remaining_analysis = analyzer.analyze(
            _compact_text(_words_text(remaining_words))
        )
        if not _is_valid_prefix_partition(
            attached_analysis,
            remaining_analysis,
            has_morpheme_boundary=_has_morpheme_boundary_at(
                _compact_text(
                    f"{left.text}{_words_text(prefix_words)}"
                    f"{_words_text(remaining_words)}"
                ),
                len(_compact_text(f"{left.text}{_words_text(prefix_words)}")),
                analyzer,
            ),
        ):
            continue
        attached = Sentence(
            text=f"{left.text}{_words_text(prefix_words)}",
            time_range=TimeRange(
                left.time_range.start_seconds,
                prefix_words[-1].time_range.end_seconds,
            ),
            words=(*left.words, *prefix_words),
            asr_boundary_word_indexes=(
                *left.asr_boundary_word_indexes,
                len(left.words),
                *(
                    len(left.words) + boundary
                    for boundary in right.asr_boundary_word_indexes
                    if boundary < prefix_count
                ),
            ),
        )
        previous_sentences = (*previous.sentences[:-1], attached)
        adjusted[index - 1] = Segment(
            position=previous.position,
            text="".join(sentence.text for sentence in previous_sentences),
            time_range=TimeRange(
                previous.time_range.start_seconds,
                prefix_words[-1].time_range.end_seconds,
            ),
            sentences=previous_sentences,
        )

        remaining = _sentence_from_words(
            remaining_words,
            asr_boundary_word_indexes=tuple(
                boundary - prefix_count
                for boundary in right.asr_boundary_word_indexes
                if boundary > prefix_count
            ),
        )
        current_sentences = (remaining, *current.sentences[1:])
        adjusted[index] = Segment(
            position=current.position,
            text="".join(sentence.text for sentence in current_sentences),
            time_range=TimeRange(
                remaining.time_range.start_seconds,
                current.time_range.end_seconds,
            ),
            sentences=current_sentences,
        )

    return tuple(
        Segment(
            position=index,
            text=segment.text,
            time_range=segment.time_range,
            sentences=segment.sentences,
        )
        for index, segment in enumerate(adjusted)
    )


def _prefix_before_reliable_pause(words: tuple[Word, ...]) -> int:
    for index in range(len(words) - 1):
        if _effective_word_gap_seconds(words[index], words[index + 1]) >= (
            DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds
        ):
            return index + 1
    return 0


def _is_morphological_continuation(
    left_text: str,
    prefix_text: str,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    left = analyzer.analyze(_compact_text(left_text))
    right = analyzer.analyze(_compact_text(prefix_text))
    if not left or not right:
        return False

    left_last = left[-1]
    right_first = right[0]
    left_pos = left_last.part_of_speech[0] if left_last.part_of_speech else ""
    right_pos = right_first.part_of_speech[0] if right_first.part_of_speech else ""
    functional_right = right_pos in {"助動詞", "助詞", "接尾辞"}
    predicate_right = right_pos in {"動詞", "形容詞", "助動詞"}
    inflected_left = left_pos in {"動詞", "形容詞", "助動詞"} and any(
        form in left_last.conjugation_form for form in ("未然形", "連用形")
    )
    return (
        functional_right
        or (inflected_left and (functional_right or predicate_right))
        or (left_pos in {"副詞", "助詞"} and predicate_right)
    )


def _contextual_right_morpheme(
    left_text: str,
    prefix_text: str,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> JapaneseMorpheme | None:
    compact_left = _compact_text(left_text)
    combined = analyzer.analyze(f"{compact_left}{_compact_text(prefix_text)}")
    cursor = 0
    for morpheme in combined:
        end = cursor + len(morpheme.surface)
        if cursor >= len(compact_left) or end > len(compact_left):
            return morpheme
        cursor = end
    return None


def _merge_high_confidence_cross_segment_continuations(
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer | None,
    *,
    max_fragment_gap_seconds: float | None = None,
) -> tuple[tuple[Segment, ...], tuple[CrossSegmentMergeDecision, ...]]:
    """Remove only ASR boundaries with strong lexical or grammatical evidence."""
    if analyzer is None:
        return segments, ()

    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    merged: list[Segment] = []
    decisions: list[CrossSegmentMergeDecision] = []
    for segment in segments:
        if not merged or not segment.sentences:
            merged.append(segment)
            continue
        previous = merged[-1]
        if not previous.sentences:
            merged.append(segment)
            continue

        left = previous.sentences[-1]
        right = segment.sentences[0]
        gap_seconds = right.time_range.start_seconds - left.time_range.end_seconds
        left_analysis = (
            analyzer.analyze(_compact_text(left.text))
            if analyzer is not None
            else ()
        )
        right_analysis = (
            analyzer.analyze(_compact_text(right.text))
            if analyzer is not None
            else ()
        )
        has_fragment_reconstruction = bool(
            left_analysis
            and right_analysis
            and _reconstructs_cross_segment_fragment(
                _compact_text(left.text),
                _compact_text(right.text),
                left_analysis,
                analyzer,
            )
        )
        expected_number = _expected_numbering_restart(left, analyzer)
        has_dependent_quotative_right = _starts_dependent_quotative_continuation(
            right.text
        )
        has_coordinated_condition = _forms_coordinated_condition(
            left_analysis,
            right_analysis,
            right.text,
        )
        if (
            not left.words
            or not right.words
            or not left_analysis
            or not right_analysis
            or _ends_with_terminal_mark(
                left.text,
                (*config.terminal_marks, "?", "!"),
            )
            or (
                _starts_independent_discourse(right.text)
                and not has_coordinated_condition
            )
            or _starts_topic_shift_expression(right_analysis)
            or (
                _starts_cross_segment_response(right.text, right_analysis)
                and not has_fragment_reconstruction
            )
            or _has_cross_segment_speaker_turn_veto(
                left.text,
                right.text,
                left_analysis,
                right_analysis,
                gap_seconds,
            )
            or (
                _is_functional_continuation(right_analysis[0])
                and not has_fragment_reconstruction
                and not has_dependent_quotative_right
            )
            or (
                expected_number is not None
                and _embedded_expected_number_index(
                    right.words,
                    expected_number,
                    analyzer,
                )
                is not None
            )
        ):
            merged.append(segment)
            continue
        score, evidence, has_fragment_reconstruction = _cross_segment_merge_score(
            left,
            right,
            gap_seconds,
            analyzer,
        )
        allowed_gap = (
            max_fragment_gap_seconds
            if has_fragment_reconstruction and max_fragment_gap_seconds is not None
            else config.max_cross_segment_fragment_gap_seconds
            if has_fragment_reconstruction
            else config.max_connective_continuation_gap_seconds
            if any(item.name == "temporal_action_question_frame" for item in evidence)
            else config.max_cross_segment_grammar_gap_seconds
        )
        if (
            gap_seconds < 0
            or gap_seconds > allowed_gap
            or score < config.cross_segment_merge_score_threshold
        ):
            merged.append(segment)
            continue

        prefix_count = _minimal_dependent_prefix_length(left, right, analyzer)
        merge_right = right
        remainder: Sentence | None = None
        if prefix_count and prefix_count < len(right.words):
            merge_right = _sentence_from_words(
                right.words[:prefix_count],
                asr_boundary_word_indexes=tuple(
                    boundary
                    for boundary in right.asr_boundary_word_indexes
                    if boundary < prefix_count
                ),
            )
            remainder = _sentence_from_words(
                right.words[prefix_count:],
                asr_boundary_word_indexes=tuple(
                    boundary - prefix_count
                    for boundary in right.asr_boundary_word_indexes
                    if boundary > prefix_count
                ),
            )

        combined = _sentence_from_words(
            (*left.words, *merge_right.words),
            asr_boundary_word_indexes=(
                *left.asr_boundary_word_indexes,
                len(left.words),
                *(
                    len(left.words) + boundary
                    for boundary in merge_right.asr_boundary_word_indexes
                ),
            ),
        )
        sentences = (
            *previous.sentences[:-1],
            combined,
            *((remainder,) if remainder is not None else ()),
            *segment.sentences[1:],
        )
        merged[-1] = Segment(
            position=previous.position,
            text="".join(sentence.text for sentence in sentences),
            time_range=TimeRange(
                previous.time_range.start_seconds,
                max(previous.time_range.end_seconds, segment.time_range.end_seconds),
            ),
            sentences=sentences,
        )
        decisions.append(
            CrossSegmentMergeDecision(
                left_segment_position=previous.position,
                right_segment_position=segment.position,
                word_index=max(len(left.words) - 1, 0),
                left_end_seconds=left.time_range.end_seconds,
                right_start_seconds=right.time_range.start_seconds,
                gap_seconds=gap_seconds,
                score=score,
                reason=(
                    "cross_asr_word_fragment_reconstruction"
                    if has_fragment_reconstruction
                    else "cross_asr_syntactic_continuation"
                ),
                left_text=left.text,
                right_text=merge_right.text,
                evidence=evidence,
            )
        )

    return (
        tuple(
            Segment(
                position=position,
                text=segment.text,
                time_range=segment.time_range,
                sentences=segment.sentences,
            )
            for position, segment in enumerate(merged)
        ),
        tuple(decisions),
    )


def _deduplicate_cross_segment_merges(
    decisions: tuple[CrossSegmentMergeDecision, ...],
) -> tuple[CrossSegmentMergeDecision, ...]:
    unique: list[CrossSegmentMergeDecision] = []
    seen: set[tuple[str, str, str, float]] = set()
    for decision in decisions:
        key = (
            decision.left_text,
            decision.right_text,
            decision.reason,
            round(decision.gap_seconds, 6),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(decision)
    return tuple(unique)


def _merge_high_confidence_adjacent_sentences(
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> tuple[tuple[Segment, ...], tuple[CrossSegmentMergeDecision, ...]]:
    """Repair false language boundaries already materialized inside a segment."""
    if analyzer is None:
        return segments, ()
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    adjusted: list[Segment] = []
    decisions: list[CrossSegmentMergeDecision] = []
    for segment in segments:
        sentences: list[Sentence] = []
        for sentence in segment.sentences:
            if not sentences:
                sentences.append(sentence)
                continue
            left = sentences[-1]
            right_analysis = analyzer.analyze(_compact_text(sentence.text))
            gap_seconds = sentence.time_range.start_seconds - left.time_range.end_seconds
            left_analysis = analyzer.analyze(_compact_text(left.text))
            if (_has_polite_or_imperative_final(left_analysis)
                    and right_analysis and _starts_independent_clause(right_analysis)
                    and _distinct_root_parse(left.text, sentence.text)):
                sentences.append(sentence)
                continue
            if _closed_clause_restart(left.text, sentence.text, analyzer):
                sentences.append(sentence)
                continue
            if _unmarked_utterance_restart(left.text, sentence.text, analyzer, False):
                sentences.append(sentence)
                continue
            score, evidence, has_fragment = _cross_segment_merge_score(
                left,
                sentence,
                gap_seconds,
                analyzer,
            )
            allowed_gap = (
                config.max_cross_segment_fragment_gap_seconds
                if has_fragment
                else config.max_cross_segment_grammar_gap_seconds
            )
            if (
                not left.words
                or not sentence.words
                or not right_analysis
                or gap_seconds < 0
                or gap_seconds > allowed_gap
                or score < config.cross_segment_merge_score_threshold
                or _ends_with_terminal_mark(
                    left.text,
                    (*config.terminal_marks, "?", "!"),
                )
                or _starts_independent_discourse(sentence.text)
                or _starts_topic_shift_expression(right_analysis)
                or (
                    _starts_cross_segment_response(sentence.text, right_analysis)
                    and not has_fragment
                )
                or _has_cross_segment_speaker_turn_veto(
                    left.text,
                    sentence.text,
                    left_analysis,
                    right_analysis,
                    gap_seconds,
                )
            ):
                sentences.append(sentence)
                continue

            sentences[-1] = _sentence_from_words(
                (*left.words, *sentence.words),
                asr_boundary_word_indexes=(
                    *left.asr_boundary_word_indexes,
                    len(left.words),
                    *(
                        len(left.words) + boundary
                        for boundary in sentence.asr_boundary_word_indexes
                    ),
                ),
            )
            decisions.append(
                CrossSegmentMergeDecision(
                    left_segment_position=segment.position,
                    right_segment_position=segment.position,
                    word_index=max(len(left.words) - 1, 0),
                    left_end_seconds=left.time_range.end_seconds,
                    right_start_seconds=sentence.time_range.start_seconds,
                    gap_seconds=gap_seconds,
                    score=score,
                    reason=(
                        "cross_asr_word_fragment_reconstruction"
                        if has_fragment
                        else "cross_asr_syntactic_continuation"
                    ),
                    left_text=left.text,
                    right_text=sentence.text,
                    evidence=evidence,
                )
            )
        adjusted.append(
            Segment(
                position=segment.position,
                text="".join(sentence.text for sentence in sentences),
                time_range=segment.time_range,
                sentences=tuple(sentences),
            )
        )
    return tuple(adjusted), tuple(decisions)


def _cross_segment_merge_score(
    left: Sentence,
    right: Sentence,
    gap_seconds: float,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> tuple[int, tuple[CrossSegmentMergeEvidence, ...], bool]:
    evidence: list[CrossSegmentMergeEvidence] = []
    left_text = _compact_text(left.text)
    right_text = _compact_text(right.text)
    left_analysis = analyzer.analyze(left_text)
    right_analysis = analyzer.analyze(right_text)
    if not left_analysis or not right_analysis:
        return 0, (), False

    if _ends_with_terminal_mark(
        left.text,
        (*DEFAULT_SENTENCE_BOUNDARY_CONFIG.terminal_marks, "?", "!"),
    ):
        evidence.append(CrossSegmentMergeEvidence("terminal_punctuation", -6))

    has_fragment_reconstruction = _reconstructs_cross_segment_fragment(
        left_text,
        right_text,
        left_analysis,
        analyzer,
    )
    if has_fragment_reconstruction:
        evidence.append(
            CrossSegmentMergeEvidence("word_fragment_reconstruction", 6)
        )

    left_last = left_analysis[-1]
    if left_text.endswith('か'):
        joined = left_text + right_text
        if len(left_text) in paired_alternative_offsets(joined, _sentence_dependencies(joined)):
            evidence.append(CrossSegmentMergeEvidence('paired_alternative_dependency', 6))
    # A following ASR segment may contain both a question and the next
    # numbered response. Judge the earliest complete prefix in that case.
    syntax_right_text = right_text
    syntax_right_analysis = right_analysis
    if left_last.part_of_speech[:2] == ("助詞", "接続助詞"):
        prefix = _first_independent_clause_prefix(right, analyzer)
        if 0 < prefix < len(right.words):
            prefix_text = _compact_text(_words_text(right.words[:prefix]))
            prefix_analysis = analyzer.analyze(prefix_text)
            if prefix_analysis:
                syntax_right_text = prefix_text
                syntax_right_analysis = prefix_analysis
    has_temporal_action_question_frame = _is_temporal_action_question_frame(
        left_analysis, right_analysis,
    )
    if _is_temporal_question_continuation(left_analysis, right_analysis):
        evidence.append(CrossSegmentMergeEvidence("temporal_question_frame", 4))
    elif has_temporal_action_question_frame:
        evidence.append(CrossSegmentMergeEvidence("temporal_action_question_frame", 4))
    elif _is_nominal_predicate_continuation(left_analysis, right_analysis):
        evidence.append(CrossSegmentMergeEvidence("modified_nominal_predicate", 4))
    elif _detached_comparative_topic(left_text, right_text, left_analysis, right_analysis):
        evidence.append(CrossSegmentMergeEvidence('detached_comparative_topic', 4))
    elif _is_strongly_incomplete_predicate(left_last):
        evidence.append(
            CrossSegmentMergeEvidence("incomplete_predicate_chain", 4)
        )
    elif _ends_with_conditional_clause(left_last):
        evidence.append(CrossSegmentMergeEvidence("conditional_clause_tail", 4))
    elif _ends_with_conjunctive_particle_chain(left_analysis):
        evidence.append(CrossSegmentMergeEvidence("conjunctive_clause_tail", 4))
    elif _ends_with_causal_connective_clause(left_analysis):
        evidence.append(CrossSegmentMergeEvidence("causal_clause_tail", 4))
    elif _ends_with_suspended_object(
        left_last,
        right_analysis,
        gap_seconds,
    ):
        evidence.append(CrossSegmentMergeEvidence("suspended_object", 4))
    elif _ends_with_quotative_topic(
        left_last,
        right_analysis,
        gap_seconds,
    ):
        evidence.append(CrossSegmentMergeEvidence("quotative_topic", 4))
        if _repeated_predicate_with_final_response(left_analysis, right_analysis):
            # A repeated predicate completed by a final particle can be an
            # independent response. This is boundary uncertainty, not proof of
            # a speaker change; do not let the quotative cue alone force a merge.
            evidence.append(CrossSegmentMergeEvidence("possible_repeated_predicate_response", -4))
    elif _ends_with_topic_location_tail(left_analysis):
        evidence.append(CrossSegmentMergeEvidence("incomplete_topic_location", 4))
    elif _ends_with_suspended_topic(left_analysis, right_analysis, gap_seconds):
        evidence.append(CrossSegmentMergeEvidence("suspended_topic_predicate", 4))
    elif _ends_with_suspended_subject(left_last, right_analysis, gap_seconds):
        evidence.append(CrossSegmentMergeEvidence("tight_subject_predicate", 4))
    elif _is_dependent_formal_noun_tail(left_analysis):
        evidence.append(CrossSegmentMergeEvidence("dependent_formal_noun", 4))
    elif (right_analysis[0].part_of_speech[:1] == ("接頭辞",)
          and _forms_contextual_adnominal_dependency(left_text, right_text, analyzer)):
        evidence.append(CrossSegmentMergeEvidence("contextual_adnominal_dependency", 4))

    if (
        _starts_independent_response(right_analysis)
        and not has_fragment_reconstruction
    ):
        evidence.append(CrossSegmentMergeEvidence("independent_response", -5))

    if _starts_dependent_quotative_continuation(right_text):
        evidence.append(CrossSegmentMergeEvidence("dependent_quotative_right", 4))
    elif _forms_coordinated_condition(left_analysis, right_analysis, right_text):
        evidence.append(CrossSegmentMergeEvidence("coordinated_condition", 4))

    if (sum(item.score for item in evidence) < 4
            and _contextual_continuation_dependency(left_text, syntax_right_text, left_analysis, syntax_right_analysis)):
        evidence.append(CrossSegmentMergeEvidence("contextual_argument_or_question_dependency", 4))

    if (gap_seconds > DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
            and not (has_temporal_action_question_frame
                     and gap_seconds <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_connective_continuation_gap_seconds)):
        evidence.append(CrossSegmentMergeEvidence("long_cross_segment_gap", -2))
    elif gap_seconds <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_dependent_continuation_gap_seconds:
        evidence.append(CrossSegmentMergeEvidence("tight_timing", 1))

    return sum(item.score for item in evidence), tuple(evidence), has_fragment_reconstruction


def _reconstructs_cross_segment_fragment(
    left_text: str,
    right_text: str,
    left_analysis: tuple[JapaneseMorpheme, ...],
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    combined = analyzer.analyze(f"{left_text}{right_text}")
    if not combined:
        return False

    cursor = 0
    boundary_morpheme: JapaneseMorpheme | None = None
    following_morpheme: JapaneseMorpheme | None = None
    has_boundary = False
    for index, morpheme in enumerate(combined):
        cursor += len(morpheme.surface)
        if cursor == len(left_text):
            has_boundary = True
            boundary_morpheme = morpheme
            if index + 1 < len(combined):
                following_morpheme = combined[index + 1]
            break
        if cursor > len(left_text):
            boundary_morpheme = morpheme
            break
    if boundary_morpheme is None:
        return False
    separate_last = left_analysis[-1]
    if not has_boundary:
        return bool(
            separate_last.part_of_speech
            and separate_last.part_of_speech[0] in {"感動詞", "接頭辞"}
            and len(separate_last.surface) <= 3
            and (
                left_text.endswith(("ー", "っ", "ゃ", "ゅ", "ょ"))
                or (
                    analyzer.analyze(right_text)
                    and _is_functional_continuation(analyzer.analyze(right_text)[0])
                )
            )
        )

    if (
        _is_strongly_incomplete_predicate(separate_last)
        and following_morpheme is not None
        and _is_functional_continuation(following_morpheme)
    ):
        return True

    # A sahen noun and its following suru predicate form one dependency,
    # even when neither token changes under joint morphological analysis.
    if (
        has_boundary
        and "サ変可能" in separate_last.part_of_speech
        and following_morpheme is not None
        and following_morpheme.dictionary_form == "する"
        and following_morpheme.part_of_speech[:2] == ("動詞", "非自立可能")
    ):
        return True

    # Joint analysis distinguishes a trailing particle from a standalone
    # interjection (e.g. a particle followed by the next speaker's response).
    if (
        has_boundary
        and following_morpheme is not None
        and following_morpheme.part_of_speech[:2] == ("助詞", "終助詞")
        and _is_complete_clause(left_analysis)
        and left_analysis[-1].part_of_speech[0] == "助動詞"
        and following_morpheme.surface in {"ね", "よ"}
        and right_text.startswith(following_morpheme.surface)
    ):
        return True

    separate_right = analyzer.analyze(right_text)
    if (
        has_boundary
        and following_morpheme is not None
        and separate_right
        and separate_right[0].part_of_speech
        and separate_right[0].part_of_speech[0] == "感動詞"
        and len(separate_right[0].surface) <= 2
        and following_morpheme.surface == separate_right[0].surface
        and _is_functional_continuation(following_morpheme)
        and following_morpheme.part_of_speech[:2]
        != separate_right[0].part_of_speech[:2]
    ):
        return True

    return bool(
        boundary_morpheme.surface == separate_last.surface
        and separate_last.part_of_speech
        and separate_last.part_of_speech[0] == "感動詞"
        and len(separate_last.surface) <= 3
        and (
            boundary_morpheme.dictionary_form != separate_last.dictionary_form
            or boundary_morpheme.part_of_speech[:2]
            != separate_last.part_of_speech[:2]
            or boundary_morpheme.conjugation_form
            != separate_last.conjugation_form
        )
    )


def _starts_cross_segment_response(
    text: str,
    analysis: tuple[JapaneseMorpheme, ...],
) -> bool:
    normalized = _compact_text(text)
    return bool(
        _starts_independent_response(analysis)
        or _is_compact_terminal_response(analysis, normalized)
        or normalized.startswith((*_RESPONSE_STARTS, "わかりました", "どういうこと"))
    )


def _is_compact_terminal_response(
    analysis: tuple[JapaneseMorpheme, ...],
    normalized_text: str,
) -> bool:
    if not analysis or len(normalized_text) > 8:
        return False
    first = analysis[0]
    last = analysis[-1]
    if (
        not first.part_of_speech
        or first.part_of_speech[0] not in {"副詞", "感動詞"}
        or last.part_of_speech[:2] != ("助詞", "終助詞")
    ):
        return False
    return bool(
        len(analysis) == 2
        or (
            len(analysis) == 3
            and analysis[1].part_of_speech
            and analysis[1].part_of_speech[0] == "助動詞"
            and analysis[1].conjugation_type in {"助動詞-ダ", "助動詞-デス"}
        )
    )


def _starts_topic_shift_expression(
    analysis: tuple[JapaneseMorpheme, ...],
) -> bool:
    if not (
        len(analysis) >= 2
        and analysis[0].part_of_speech
        and analysis[0].part_of_speech[0] == "代名詞"
        and analysis[1].part_of_speech
        and analysis[1].part_of_speech[0] == "助詞"
        and analysis[1].dictionary_form in {"より", "では"}
    ):
        return False
    if analysis[1].dictionary_form == "では":
        return True
    return bool(
        len(analysis) >= 3
        and analysis[2].part_of_speech
        and analysis[2].part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
    )


def _is_strongly_incomplete_predicate(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
        and any(
            form in morpheme.conjugation_form
            for form in ("未然形", "連用形", "接続形")
        )
    )


def _ends_with_conditional_clause(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
        and "仮定形" in morpheme.conjugation_form
    )


def _ends_with_conjunctive_particle(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech[:2] == ("助詞", "接続助詞")
        and morpheme.dictionary_form in {"て", "で"}
    )


def _ends_with_suspended_object(
    morpheme: JapaneseMorpheme,
    right: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
) -> bool:
    return bool(
        gap_seconds
        <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
        and morpheme.part_of_speech[:2] == ("助詞", "格助詞")
        and morpheme.dictionary_form == "を"
        and _has_early_predicate(right)
    )


def _ends_with_quotative_topic(
    morpheme: JapaneseMorpheme,
    right: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
) -> bool:
    return bool(
        gap_seconds
        <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
        and morpheme.part_of_speech
        and morpheme.part_of_speech[0] == "助詞"
        and morpheme.dictionary_form == "って"
        and _has_early_predicate(right)
    )


def _repeated_predicate_with_final_response(left, right):
    """Identify a repeated predicate followed by a complete discourse ending."""
    if len(left) < 3 or not right or right[0].part_of_speech[0] != "動詞":
        return False
    left_predicate = None
    for morpheme in reversed(left[:-1]):
        if not morpheme.part_of_speech:
            return False
        if morpheme.part_of_speech[0] == "動詞":
            left_predicate = morpheme
            break
        if morpheme.part_of_speech[0] != "助動詞":
            return False
    if left_predicate is None or left_predicate.dictionary_form != right[0].dictionary_form:
        return False
    # Limit the candidate to the first predicate phrase, before another verb.
    for morpheme in right[1:]:
        if morpheme.part_of_speech[:2] == ("助詞", "終助詞"):
            return True
        if morpheme.part_of_speech[0] not in {"助動詞", "助詞"}:
            return False
    return False


def _has_early_predicate(morphemes: tuple[JapaneseMorpheme, ...]) -> bool:
    return any(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0]
        in {"動詞", "形容詞", "形状詞", "助動詞"}
        for morpheme in morphemes[:4]
    )


def _starts_dependent_quotative_continuation(text: str) -> bool:
    return _compact_text(text).startswith(("っていう", "という"))


def _forms_coordinated_condition(
    left: tuple[JapaneseMorpheme, ...],
    right: tuple[JapaneseMorpheme, ...],
    right_text: str,
) -> bool:
    if not left or not right or not _compact_text(right_text).startswith("そして"):
        return False
    left_last = left[-1]
    return bool(
        left_last.dictionary_form == "たい"
        and left_last.part_of_speech
        and left_last.part_of_speech[0] == "助動詞"
        and _ends_with_conditional_clause(right[-1])
    )


def _is_dependent_formal_noun_tail(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    if len(morphemes) < 2 or morphemes[-1].dictionary_form != "ほか":
        return False
    previous = morphemes[-2]
    return bool(
        previous.part_of_speech
        and previous.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
        and "連体形" in previous.conjugation_form
    )


def _ends_with_topic_location_tail(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    return bool(
        len(morphemes) >= 2
        and morphemes[-2].part_of_speech[:2] == ("助詞", "格助詞")
        and morphemes[-2].dictionary_form == "で"
        and morphemes[-1].part_of_speech[:2] == ("助詞", "係助詞")
        and morphemes[-1].dictionary_form == "は"
    )


def _ends_with_suspended_topic(
    left: tuple[JapaneseMorpheme, ...],
    right: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
) -> bool:
    return bool(
        gap_seconds
        <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
        and len(left) >= 2
        and left[-1].part_of_speech[:2] == ("助詞", "係助詞")
        and left[-1].dictionary_form == "は"
        and left[-2].part_of_speech
        and left[-2].part_of_speech[0] in {"名詞", "代名詞"}
        and _has_early_predicate(right)
    )


def _ends_with_suspended_subject(
    left_last: JapaneseMorpheme,
    right: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
) -> bool:
    return bool(
        gap_seconds
        <= DEFAULT_SENTENCE_BOUNDARY_CONFIG.max_cross_segment_grammar_gap_seconds
        and left_last.part_of_speech[:2] == ("助詞", "格助詞")
        and left_last.dictionary_form == "が"
        and _has_early_predicate(right)
    )


def _merge_adjacent_dependent_continuations(
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> tuple[Segment, ...]:
    """Join cross-segment continuations supported by timing and grammar."""
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    merged: list[Segment] = []
    for segment in segments:
        if not merged or not segment.sentences:
            merged.append(segment)
            continue

        previous = merged[-1]
        if not previous.sentences:
            merged.append(segment)
            continue

        left = previous.sentences[-1]
        right = segment.sentences[0]
        left_analysis = (
            analyzer.analyze(_compact_text(left.text))
            if analyzer is not None
            else ()
        )
        right_analysis = (
            analyzer.analyze(_compact_text(right.text))
            if analyzer is not None
            else ()
        )
        gap_seconds = (
            right.time_range.start_seconds - left.time_range.end_seconds
        )
        expected_number = _expected_numbering_restart(left, analyzer)
        preserves_numbering_restart = bool(
            analyzer is not None
            and expected_number is not None
            and _embedded_expected_number_index(
                right.words,
                expected_number,
                analyzer,
            )
            is not None
        )
        if (
            not left.words
            or not right.words
            or gap_seconds < 0
            or gap_seconds > config.max_continuation_candidate_gap_seconds
            or preserves_numbering_restart
            or _ends_with_terminal_mark(
                left.text,
                (*config.terminal_marks, "?", "!"),
            )
            or (
                analyzer is not None
                and _starts_cross_segment_response(right.text, right_analysis)
            )
            or (
                analyzer is not None
                and _has_cross_segment_speaker_turn_veto(
                    left.text,
                    right.text,
                    left_analysis,
                    right_analysis,
                    gap_seconds,
                )
            )
            or (
                analyzer is not None
                and _starts_topic_shift_expression(right_analysis)
            )
            or (
                analyzer is not None
                and _is_short_response(left.text, left_analysis)
                and _starts_independent_clause(right_analysis)
            )
            or _continuation_evidence_score(
                left,
                right,
                gap_seconds,
                analyzer,
            )
            < config.continuation_score_threshold
        ):
            merged.append(segment)
            continue

        prefix_count = _minimal_dependent_prefix_length(left, right, analyzer)
        prefix_words = right.words[:prefix_count]
        if prefix_count and prefix_count < len(right.words):
            attached = _sentence_from_words(
                (*left.words, *prefix_words),
                asr_boundary_word_indexes=(
                    *left.asr_boundary_word_indexes,
                    len(left.words),
                    *(
                        len(left.words) + boundary
                        for boundary in right.asr_boundary_word_indexes
                        if boundary < prefix_count
                    ),
                ),
            )
            previous_sentences = (*previous.sentences[:-1], attached)
            merged[-1] = Segment(
                position=previous.position,
                text="".join(sentence.text for sentence in previous_sentences),
                time_range=TimeRange(
                    previous.time_range.start_seconds,
                    attached.time_range.end_seconds,
                ),
                sentences=previous_sentences,
            )
            remainder = _sentence_from_words(
                right.words[prefix_count:],
                asr_boundary_word_indexes=tuple(
                    boundary - prefix_count
                    for boundary in right.asr_boundary_word_indexes
                    if boundary > prefix_count
                ),
            )
            remaining_sentences = (remainder, *segment.sentences[1:])
            merged.append(
                Segment(
                    position=segment.position,
                    text="".join(sentence.text for sentence in remaining_sentences),
                    time_range=TimeRange(
                        remainder.time_range.start_seconds,
                        segment.time_range.end_seconds,
                    ),
                    sentences=remaining_sentences,
                )
            )
            continue

        combined = Sentence(
            text=f"{left.text}{right.text}",
            time_range=TimeRange(
                left.time_range.start_seconds,
                right.time_range.end_seconds,
            ),
            words=(*left.words, *right.words),
            asr_boundary_word_indexes=(
                *left.asr_boundary_word_indexes,
                len(left.words),
                *(
                    len(left.words) + boundary
                    for boundary in right.asr_boundary_word_indexes
                ),
            ),
        )
        sentences = (
            *previous.sentences[:-1],
            combined,
            *segment.sentences[1:],
        )
        merged[-1] = Segment(
            position=previous.position,
            text="".join(sentence.text for sentence in sentences),
            time_range=TimeRange(
                previous.time_range.start_seconds,
                segment.time_range.end_seconds,
            ),
            sentences=sentences,
        )

    return tuple(
        Segment(
            position=position,
            text=segment.text,
            time_range=segment.time_range,
            sentences=segment.sentences,
        )
        for position, segment in enumerate(merged)
    )


def _expected_numbering_restart(
    sentence: Sentence,
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> int | None:
    if analyzer is None:
        return None
    starts = _structured_numbering_start_indexes(
        sentence.words,
        analyzer,
        _asr_boundary_word_indexes(sentence),
    )
    if not starts:
        return None
    last_index = max(starts)
    candidate = _numbering_candidate(
        sentence.words,
        last_index,
        sentence.words[last_index],
        analyzer,
        _asr_boundary_word_indexes(sentence),
    )
    return candidate.value + 1 if candidate is not None else None


def _prefix_cuts_lexical_dependency(left_text, right_text):
    """A locally complete-looking prefix cannot sever a joint lexical unit."""
    offset = len(_compact_text(left_text))
    tokens = _sentence_dependencies(_compact_text(left_text + right_text))
    return any(
        token.start < offset < token.end
        or (token.relation in {"compound", "fixed", "flat", "nummod"}
            and ((token.end <= offset < token.head_end)
                 or (token.head_end <= offset < token.end)))
        for token in tokens
    )


def _minimal_dependent_prefix_length(
    left: Sentence,
    right: Sentence,
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> int:
    """Return the shortest prefix that completes the left without consuming a new clause."""
    if analyzer is None or len(right.words) < 2:
        return len(right.words)
    joined = _compact_text(left.text + right.text)
    alternatives = (paired_alternative_offsets(joined, _sentence_dependencies(joined))
                    if _compact_text(left.text).endswith('か') else frozenset())
    paired_end = max(alternatives, default=0) if len(_compact_text(left.text)) in alternatives else 0
    for count in range(1, len(right.words)):
        combined_text = _compact_text(
            f"{left.text}{_words_text(right.words[:count])}"
        )
        if len(combined_text) <= paired_end:
            continue
        combined = analyzer.analyze(combined_text)
        remainder_text = _words_text(right.words[count:])
        remainder = analyzer.analyze(_compact_text(remainder_text))
        starts_independent_response = _starts_cross_segment_response(
            remainder_text,
            remainder,
        )
        if (
            combined
            and remainder
            and _is_complete_clause(combined)
            and (
                starts_independent_response
                or _starts_independent_clause(remainder)
            )
            and (
                starts_independent_response
                or not _has_cross_boundary_morphological_dependency(
                    combined_text,
                    remainder_text,
                    analyzer,
                )
            )
            and not (
                (contextual := _contextual_right_morpheme(combined_text, remainder_text, analyzer))
                and _is_functional_continuation(contextual)
            )
            and _is_valid_prefix_partition(
                combined,
                remainder,
                has_morpheme_boundary=_has_morpheme_boundary_at(
                    f"{combined_text}{_compact_text(_words_text(right.words[count:]))}",
                    len(combined_text),
                    analyzer,
                ),
            )
            and not _next_single_character_extends_inflection(
                combined_text,
                right.words[count],
                analyzer,
            )
            and not _prefix_cuts_lexical_dependency(combined_text, remainder_text)
        ):
            return count
    return len(right.words)


def _is_valid_prefix_partition(
    attached: tuple[JapaneseMorpheme, ...],
    remainder: tuple[JapaneseMorpheme, ...],
    *,
    has_morpheme_boundary: bool = True,
) -> bool:
    """Require both sides of a migrated prefix to remain grammatical units."""
    if not attached or not remainder or not has_morpheme_boundary:
        return False
    first = remainder[0]
    if _starts_with_functional_fragment(first):
        return False
    if _starts_with_unfinished_conjunction(remainder):
        return False
    if _crosses_adnominal_dependency(attached[-1], first):
        return False
    return bool(
        _is_complete_clause(remainder)
        or _is_independent_response_start(first)
        or _starts_structural_restart(remainder)
        or _starts_independent_clause(remainder)
    )


def _has_morpheme_boundary_at(
    text: str,
    offset: int,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    cursor = 0
    for morpheme in analyzer.analyze(text):
        cursor += len(morpheme.surface)
        if cursor == offset:
            return True
        if cursor > offset:
            return False
    return False


def _starts_with_functional_fragment(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0] in {"助詞", "助動詞", "接尾辞"}
    )


def _starts_with_unfinished_conjunction(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    first = morphemes[0]
    return bool(
        first.part_of_speech
        and first.part_of_speech[0] == "接続詞"
        and not _is_complete_clause(morphemes)
    )


def _crosses_adnominal_dependency(
    left: JapaneseMorpheme,
    right: JapaneseMorpheme,
) -> bool:
    return bool(
        left.part_of_speech
        and right.part_of_speech
        and left.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
        and "連体形" in left.conjugation_form
        and right.part_of_speech[0] in {"名詞", "代名詞"}
    )


def _next_single_character_extends_inflection(
    prefix_text: str,
    next_word: Word,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    character = _word_text(next_word)
    if len(character) != 1 or unicodedata.category(character).startswith("P"):
        return False
    before = analyzer.analyze(prefix_text)
    after = analyzer.analyze(f"{prefix_text}{character}")
    if not before or not after:
        return False
    previous_last = before[-1]
    extended_last = after[-1]
    return bool(
        previous_last.part_of_speech
        and extended_last.part_of_speech
        and previous_last.part_of_speech[0] == extended_last.part_of_speech[0]
        and previous_last.dictionary_form
        and previous_last.dictionary_form == extended_last.dictionary_form
        and previous_last.conjugation_form
        and previous_last.conjugation_form == extended_last.conjugation_form
        and extended_last.surface == f"{previous_last.surface}{character}"
    )


def _is_complete_clause(morphemes: tuple[JapaneseMorpheme, ...]) -> bool:
    last = morphemes[-1]
    if not last.part_of_speech:
        return False
    major = last.part_of_speech[0]
    minor = last.part_of_speech[1] if len(last.part_of_speech) > 1 else ""
    if major == "補助記号":
        return minor == "句点"
    if major == "助詞" and minor == "終助詞":
        return True
    return major in {"動詞", "形容詞", "助動詞"} and (
        "終止形" in last.conjugation_form or "意志推量形" in last.conjugation_form
    )


def _starts_independent_clause(morphemes: tuple[JapaneseMorpheme, ...]) -> bool:
    return bool(morphemes) and _is_strong_independent_start(morphemes[0])


def _is_strong_independent_start(morpheme: JapaneseMorpheme) -> bool:
    return bool(morpheme.part_of_speech) and morpheme.part_of_speech[0] in {
        "感動詞", "接続詞", "副詞", "代名詞", "名詞", "連体詞", "接頭辞",
        "形状詞",
    }


def _ends_in_connective_form(morphemes: tuple[JapaneseMorpheme, ...]) -> bool:
    last = morphemes[-1]
    return bool(
        last.part_of_speech
        and last.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
        and any(
            form in last.conjugation_form
            for form in ("連用形", "接続形")
        )
    )


def _starts_independent_response(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    first = morphemes[0]
    return bool(
        first.part_of_speech
        and (
            first.part_of_speech[0] == "感動詞"
            or (
                first.part_of_speech[0] == "名詞"
                and len(first.part_of_speech) > 1
                and first.part_of_speech[1] == "感動詞的"
            )
        )
    )


def _starts_structural_restart(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    if not morphemes:
        return False
    first = morphemes[0]
    if _is_numeric_morpheme(first):
        return len(morphemes) == 1 or _is_enumeration_delimiter(morphemes[1])
    return bool(
        len(morphemes) >= 2
        and _is_restart_label(first)
        and _is_numeric_morpheme(morphemes[1])
    )


def _is_restart_label(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0] in {"名詞", "接頭辞"}
        and not _is_numeric_morpheme(morpheme)
    )


def _is_numeric_morpheme(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.surface.isdecimal()
        or (
            len(morpheme.part_of_speech) > 1
            and morpheme.part_of_speech[0] == "名詞"
            and morpheme.part_of_speech[1] == "数詞"
        )
    )


def _is_enumeration_delimiter(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0] == "補助記号"
        and len(morpheme.part_of_speech) > 1
        and morpheme.part_of_speech[1] in {"読点", "括弧開", "括弧閉"}
    )


def _is_question_clause(morphemes: tuple[JapaneseMorpheme, ...]) -> bool:
    last = morphemes[-1]
    return bool(
        last.part_of_speech
        and last.part_of_speech[0] == "助詞"
        and len(last.part_of_speech) > 1
        and last.part_of_speech[1] == "終助詞"
    )


def _independent_adverbial_response(left_text, right_text, analyzer):
    """Detect a short marked response preceding a separate adverb-led clause."""
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    if not left_text or len(left_text) > 4 or not right_text:
        return False
    left, right = analyzer.analyze(left_text), analyzer.analyze(right_text)
    if (len(left) != 2 or left[0].part_of_speech[0] != "副詞"
            or left[1].part_of_speech[0] != "助詞"
            or not right or right[0].part_of_speech[0] != "副詞"):
        return False
    tokens = _sentence_dependencies(left_text + right_text)
    onset = next((t for t in tokens if t.start == 0 and t.end == len(left[0].surface)), None)
    marker = next((t for t in tokens if t.end == len(left_text) and t.relation == "mark"
                   and onset and t.head_start == onset.start), None)
    return bool(onset and onset.relation == "advmod" and onset.head_start >= len(left_text)
                and marker and any(t.relation == "ROOT" and t.start >= len(left_text)
                                   for t in tokens))


def _is_attached_discourse_prefix(left_text: str, right_text: str) -> bool:
    """Detect a connective attached to the following clause by dependency."""
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    if not left_text or not right_text:
        return False
    tokens = _sentence_dependencies(left_text + right_text)
    prefix = [t for t in tokens if t.end <= len(left_text)]
    return bool(prefix and any(
        t.relation == "cc" and t.part_of_speech == "CCONJ"
        and t.head_start >= len(left_text) for t in prefix
    ) and not any(t.relation == "ROOT" for t in prefix))


def _is_interrogative_clause(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    return _is_question_clause(morphemes) and morphemes[-1].surface in {"か", "の"}


def _continuation_evidence_score(
    left: Sentence,
    right: Sentence,
    gap_seconds: float,
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> int:
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    score = 0
    right_text = _compact_text(right.text)
    if gap_seconds <= config.max_dependent_continuation_gap_seconds:
        score += config.close_timing_evidence_score
    if right_text.startswith(config.dependent_continuation_prefixes):
        score += config.dependent_prefix_evidence_score
    if analyzer is None:
        return score

    left_analysis = analyzer.analyze(_compact_text(left.text))
    right_analysis = analyzer.analyze(_compact_text(right.text))
    if not left_analysis or not right_analysis:
        return score
    left_last = left_analysis[-1]
    right_first = right_analysis[0]
    contextual_right = _contextual_right_morpheme(
        left.text,
        right.text,
        analyzer,
    )
    dependency_first = contextual_right or right_first
    if _is_functional_continuation(dependency_first):
        score += config.functional_continuation_evidence_score
    if _forms_adverb_predicate_continuation(left_last, dependency_first):
        score += config.dependent_prefix_evidence_score
    if _forms_adverb_clause_continuation(left_last, right_analysis):
        score += config.functional_continuation_evidence_score
    if _forms_adverbial_nonfinite_dependency(left_analysis, right_analysis):
        score += config.functional_continuation_evidence_score
    if _forms_contextual_adnominal_dependency(left.text, right.text, analyzer):
        score += config.dependent_prefix_evidence_score
    if (
        contextual_right is not None
        and _is_functional_continuation(contextual_right)
        and not _is_functional_continuation(right_first)
    ):
        score += config.functional_continuation_evidence_score
    if _is_incomplete_left_context(left_last) or _forms_auxiliary_chain(
        left_last,
        dependency_first,
    ):
        score += config.incomplete_left_evidence_score
    elif _has_clause_completing_prefix(left, right, analyzer):
        score += config.incomplete_left_evidence_score
    return score


def _has_clause_completing_prefix(
    left: Sentence,
    right: Sentence,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    for count in range(1, len(right.words) + 1):
        combined = analyzer.analyze(
            _compact_text(f"{left.text}{_words_text(right.words[:count])}")
        )
        if combined and _is_complete_clause(combined):
            return True
    return False


def _is_functional_continuation(morpheme: JapaneseMorpheme) -> bool:
    return bool(morpheme.part_of_speech) and morpheme.part_of_speech[0] in {
        "助詞",
        "助動詞",
        "接尾辞",
    }


def _is_incomplete_left_context(morpheme: JapaneseMorpheme) -> bool:
    if not morpheme.part_of_speech:
        return False
    major = morpheme.part_of_speech[0]
    if major in {
        "名詞",
        "代名詞",
        "副詞",
        "連体詞",
        "接頭辞",
    }:
        return True
    return major in {"動詞", "形容詞", "助動詞"} and any(
        form in morpheme.conjugation_form
        for form in ("未然形", "連用形", "連体形")
    )


def _forms_auxiliary_chain(
    left: JapaneseMorpheme,
    right: JapaneseMorpheme,
) -> bool:
    return bool(
        left.part_of_speech
        and right.part_of_speech
        and left.part_of_speech[0] == "助動詞"
        and right.part_of_speech[0] == "助動詞"
    )


def _forms_adverb_predicate_continuation(
    left: JapaneseMorpheme,
    right: JapaneseMorpheme,
) -> bool:
    return bool(
        left.part_of_speech
        and right.part_of_speech
        and left.part_of_speech[0] == "副詞"
        and right.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
    )


def _forms_adverb_clause_continuation(
    left: JapaneseMorpheme,
    right: tuple[JapaneseMorpheme, ...],
) -> bool:
    return bool(
        left.part_of_speech
        and left.part_of_speech[0] == "副詞"
        and right
        and _starts_independent_clause(right)
        and any(
            item.part_of_speech
            and item.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
            for item in right
        )
    )


def _has_cross_boundary_morphological_dependency(
    left_text: str,
    right_text: str,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    if _forms_contextual_adnominal_dependency(left_text, right_text, analyzer):
        return True
    left = analyzer.analyze(_compact_text(left_text))
    right = analyzer.analyze(_compact_text(right_text))
    contextual_right = _contextual_right_morpheme(
        left_text,
        right_text,
        analyzer,
    )
    if not left or not right or contextual_right is None:
        return False
    contextual_dependency = bool(
        _is_functional_continuation(contextual_right)
        and not _is_functional_continuation(right[0])
        and left[-1].part_of_speech
        and left[-1].part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
    )
    return contextual_dependency or _forms_adverbial_nonfinite_dependency(
        left,
        right,
    )


def _has_conjunctive_predicate_continuation(
    left_text: str,
    right_text: str,
    analyzer: JapaneseMorphologicalAnalyzer,
) -> bool:
    left = analyzer.analyze(_compact_text(left_text))
    right = analyzer.analyze(_compact_text(right_text))
    return bool(
        left
        and right
        and _ends_with_conjunctive_particle_chain(left)
        and right[0].part_of_speech
        and right[0].part_of_speech[0]
        in {"動詞", "形容詞", "助動詞"}
    )


def _ends_with_conjunctive_particle_chain(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    if not morphemes:
        return False
    if _ends_with_conjunctive_particle(morphemes[-1]):
        return True
    return bool(
        len(morphemes) >= 2
        and morphemes[-1].part_of_speech[:2] == ("助詞", "係助詞")
        and morphemes[-1].dictionary_form == "も"
        and _ends_with_conjunctive_particle(morphemes[-2])
    )


def _ends_with_causal_connective_clause(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    if not morphemes:
        return False
    last = morphemes[-1]
    return bool(
        last.part_of_speech[:2] == ("助詞", "接続助詞")
        and last.dictionary_form in {"から", "ので"}
    )


def _forms_adverbial_nonfinite_dependency(
    left: tuple[JapaneseMorpheme, ...],
    right: tuple[JapaneseMorpheme, ...],
) -> bool:
    if not left or not right:
        return False
    left_last = left[-1]
    right_first = right[0]
    if not right_first.part_of_speech or right_first.part_of_speech[0] not in {
        "動詞",
        "形容詞",
        "助動詞",
    }:
        return False
    if not any(
        form in right_first.conjugation_form
        for form in ("未然形", "連用形", "接続形")
    ):
        return False
    if not left_last.part_of_speech:
        return False
    if left_last.part_of_speech[0] == "副詞":
        return True
    if left_last.conjugation_type in {"助動詞-ダ", "助動詞-デス"}:
        return bool(
            len(left) > 1
            and left[-2].part_of_speech
            and left[-2].part_of_speech[0] == "形状詞"
            and any(
                form in left_last.conjugation_form
                for form in ("連用形", "接続形")
            )
        )
    return bool(
        left_last.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
        and any(
            form in left_last.conjugation_form
            for form in ("連用形", "接続形")
        )
    )


def _merge_adjacent_connective_continuations(
    segments: tuple[Segment, ...],
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> tuple[Segment, ...]:
    """Join a connective te-form segment to its following main clause."""
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    merged: list[Segment] = []
    for segment in segments:
        if not merged or not segment.sentences:
            merged.append(segment)
            continue

        previous = merged[-1]
        if not previous.sentences:
            merged.append(segment)
            continue

        left = previous.sentences[-1]
        right = segment.sentences[0]
        left_analysis = (
            analyzer.analyze(_compact_text(left.text))
            if analyzer is not None
            else ()
        )
        right_analysis = (
            analyzer.analyze(_compact_text(right.text))
            if analyzer is not None
            else ()
        )
        gap_seconds = right.time_range.start_seconds - left.time_range.end_seconds
        if (
            not left.words
            or not right.words
            or gap_seconds < 0
            or gap_seconds > config.max_connective_continuation_gap_seconds
            or (
                analyzer is not None
                and gap_seconds >= config.min_pause_seconds
                and right_analysis
                and right_analysis[0].surface == "する"
                and len(right_analysis) > 1
                and right_analysis[1].surface == "と"
                and any(token.start == 0 and token.relation == "cc"
                        for token in _sentence_dependencies(_compact_text(right.text)))
            )
            or _starts_independent_discourse(right.text)
            or (
                analyzer is not None
                and _starts_cross_segment_response(right.text, right_analysis)
            )
            or (
                analyzer is not None
                and _has_cross_segment_speaker_turn_veto(
                    left.text,
                    right.text,
                    left_analysis,
                    right_analysis,
                    gap_seconds,
                )
            )
            or (
                analyzer is not None
                and _starts_topic_shift_expression(right_analysis)
            )
            or (
                analyzer is not None
                and _is_short_response(left.text, left_analysis)
                and _starts_independent_clause(right_analysis)
            )
            or not _has_connective_tail(left.text, analyzer)
            or not _connective_merge_has_score_advantage(
                left,
                right,
                gap_seconds,
                analyzer,
            )
        ):
            merged.append(segment)
            continue

        joined_left = (
            _append_comma(left)
            if gap_seconds >= config.min_pause_seconds
            else left
        )
        combined = Sentence(
            text=f"{joined_left.text}{right.text}",
            time_range=TimeRange(
                joined_left.time_range.start_seconds,
                right.time_range.end_seconds,
            ),
            words=(*joined_left.words, *right.words),
            asr_boundary_word_indexes=(
                *joined_left.asr_boundary_word_indexes,
                len(joined_left.words),
                *(
                    len(joined_left.words) + boundary
                    for boundary in right.asr_boundary_word_indexes
                ),
            ),
        )
        sentences = (
            *previous.sentences[:-1],
            combined,
            *segment.sentences[1:],
        )
        merged[-1] = Segment(
            position=previous.position,
            text="".join(sentence.text for sentence in sentences),
            time_range=TimeRange(
                previous.time_range.start_seconds,
                segment.time_range.end_seconds,
            ),
            sentences=sentences,
        )

    return tuple(
        Segment(
            position=position,
            text=segment.text,
            time_range=segment.time_range,
            sentences=segment.sentences,
        )
        for position, segment in enumerate(merged)
    )


def _connective_merge_has_score_advantage(
    left: Sentence,
    right: Sentence,
    gap_seconds: float,
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> bool:
    if analyzer is None:
        return True
    left_analysis = analyzer.analyze(_compact_text(left.text))
    right_analysis = analyzer.analyze(_compact_text(right.text))
    if not left_analysis or not right_analysis:
        return False
    continuation_score = _connective_continuation_score(
        left_analysis,
        right_analysis,
        gap_seconds,
    )
    transition_score = _turn_transition_score(
        left_analysis,
        right_analysis,
        gap_seconds,
    )
    return continuation_score >= (
        transition_score
        + DEFAULT_SENTENCE_BOUNDARY_CONFIG.connective_merge_score_margin
    )


def _connective_continuation_score(
    left: tuple[JapaneseMorpheme, ...],
    right: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
) -> int:
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    score = 0
    left_last = left[-1]
    right_first = right[0]
    if _is_connective_morpheme(left_last) or _is_nonfinal_particle(left_last):
        score += 4
    elif _is_incomplete_left_context(left_last):
        score += 2
    if _is_functional_continuation(right_first) or _is_non_independent_predicate(
        right_first
    ):
        score += 4
    elif (
        not _is_independent_response_start(right_first)
        and not _is_independent_predicate(right_first)
        and not _is_interrogative_clause(right)
    ):
        score += 2
    if gap_seconds <= config.max_dependent_continuation_gap_seconds:
        score += 1
    return score


def _turn_transition_score(
    left: tuple[JapaneseMorpheme, ...],
    right: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
) -> int:
    config = DEFAULT_SENTENCE_BOUNDARY_CONFIG
    del left
    score = 0
    right_first = right[0]
    if _is_independent_response_start(right_first):
        score += 5
    if _is_complete_clause(right):
        score += 2
    if _is_interrogative_clause(right):
        score += 3
    if _is_independent_predicate(right_first) and _is_complete_clause(right):
        score += 3
    if gap_seconds >= config.min_pause_seconds:
        score += 1
    return score


def _is_connective_morpheme(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech
        and (
            (
                morpheme.part_of_speech[0] == "助詞"
                and len(morpheme.part_of_speech) > 1
                and morpheme.part_of_speech[1] == "接続助詞"
            )
            or (
                morpheme.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
                and any(
                    form in morpheme.conjugation_form
                    for form in ("連用形", "接続形")
                )
            )
        )
    )


def _is_nonfinal_particle(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        len(morpheme.part_of_speech) > 1
        and morpheme.part_of_speech[0] == "助詞"
        and morpheme.part_of_speech[1] != "終助詞"
    )


def _is_non_independent_predicate(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        len(morpheme.part_of_speech) > 1
        and morpheme.part_of_speech[0] in {"動詞", "形容詞"}
        and morpheme.part_of_speech[1] == "非自立可能"
    )


def _is_independent_predicate(morpheme: JapaneseMorpheme) -> bool:
    return bool(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0] in {"動詞", "形容詞"}
        and not _is_non_independent_predicate(morpheme)
    )


def _is_independent_response_start(morpheme: JapaneseMorpheme) -> bool:
    if not morpheme.part_of_speech:
        return False
    major = morpheme.part_of_speech[0]
    if major in {"感動詞", "接続詞", "副詞"}:
        return True
    return bool(
        major == "名詞"
        and len(morpheme.part_of_speech) > 1
        and morpheme.part_of_speech[1] == "感動詞的"
    )


def _ends_with_connective_te(text: str) -> bool:
    normalized = _compact_text(text)
    if not normalized or normalized.endswith(("、", ",")):
        return False
    return normalized.endswith(("て", "で"))


def _has_connective_tail(
    text: str,
    analyzer: JapaneseMorphologicalAnalyzer | None,
) -> bool:
    if _ends_with_connective_te(text):
        return True
    if analyzer is None:
        return False
    analyzed = analyzer.analyze(_compact_text(text))
    return bool(
        analyzed
        and not _is_complete_clause(analyzed)
        and (
            _is_connective_morpheme(analyzed[-1])
            or _is_nonfinal_particle(analyzed[-1])
        )
    )


def _starts_independent_discourse(text: str) -> bool:
    return _compact_text(text).startswith(_INDEPENDENT_DISCOURSE_STARTS)


def _has_cross_segment_speaker_turn_veto(
    left_text: str,
    right_text: str,
    left: tuple[JapaneseMorpheme, ...],
    right: tuple[JapaneseMorpheme, ...],
    gap_seconds: float,
) -> bool:
    if not left or not right:
        return False
    if _conversation_restart_boundary(left_text, right_text, None, left, right):
        return True
    if _independent_polite_question_restart(left_text, right_text, left, right):
        return True
    if _paused_reported_clause_before_conditional(left, right, gap_seconds):
        return True
    if _paused_conjunctive_discourse_restart(left, right, gap_seconds):
        return True
    if (_ends_with_quotative_topic(left[-1], right, gap_seconds)
            and _repeated_predicate_with_final_response(left, right)):
        return True
    # A reconstructed independent clause boundary must survive later merge
    # passes, even when both clauses belong to the same speaker.
    if _contextual_discourse_restart(_compact_text(left_text), _compact_text(right_text), left, right):
        return True
    normalized_right = _compact_text(right_text)
    if normalized_right.startswith("すいません"):
        return True
    if _is_compact_acknowledgement(right, normalized_right):
        return True
    if _starts_first_person_agreement(right) and (
        _contains_first_person_subject(left)
        or _is_addressee_request(left)
    ):
        return True
    if _starts_disclosure_restart(right):
        return True
    if (
        gap_seconds >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds
        and _is_deictic_elliptical_subject(left)
        and _is_complete_clause(right)
    ):
        return True
    return _ends_with_negative_request(left) and _repeats_addressee(left, right)


def _paused_reported_clause_before_conditional(left, right, gap_seconds):
    """Keep a completed reporting clause separate from a following condition."""
    if (len(left) < 3 or len(right) < 3
            or gap_seconds < DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds):
        return False
    return bool(
        left[-3].part_of_speech[:2] == ("助詞", "準体助詞")
        and left[-2].part_of_speech[:1] == ("助動詞",)
        and left[-2].conjugation_type == "助動詞-ダ"
        and left[-1].part_of_speech[:2] == ("助詞", "副助詞")
        and right[0].part_of_speech[:1] == ("名詞",)
        and right[1].part_of_speech[:1] == ("動詞",)
        and "仮定形" in right[1].conjugation_form
        and right[2].part_of_speech[:2] == ("助詞", "接続助詞")
    )


def _paused_conjunctive_discourse_restart(left, right, gap_seconds):
    """Protect a strongly marked discourse restart, without asserting who spoke.

    A pause alone is insufficient: reported speech and anaphoric subject
    continuations may have the same gap. For adjacent segments or sentences,
    require a conjunctive tail and a marked independent evaluative or
    retrospective framing in the following clause.
    """
    if (not left or not right or not _ends_with_conjunctive_particle_chain(left)
            or gap_seconds < DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds):
        return False
    # An explanatory nominalizer (いい"ん"です) may sit between the adjective
    # and the copula; it does not change the evaluative-restart structure.
    nominalizer = int(
        len(right) >= 6
        and right[3].part_of_speech[:2] == ("助詞", "準体助詞")
    )
    evaluative_restart = bool(
        len(right) >= 5 + nominalizer
        and right[0].part_of_speech[:1] == ("代名詞",)
        and right[1].part_of_speech[:2] == ("助詞", "係助詞")
        and right[2].part_of_speech[:1] == ("形容詞",)
        and right[3 + nominalizer].part_of_speech[:1] == ("助動詞",)
        and right[4 + nominalizer].part_of_speech[:2] == ("助詞", "接続助詞")
    )
    retrospective_restart = bool(
        len(right) >= 5
        and right[0].part_of_speech[:1] == ("連体詞",)
        and right[1].part_of_speech[:3] == ("名詞", "普通名詞", "副詞可能")
        and any(
            right[i].part_of_speech[:1] == ("動詞",)
            and right[i + 1].conjugation_type == "助動詞-タ"
            and right[i + 2].part_of_speech[:2] == ("助詞", "準体助詞")
            for i in range(2, min(len(right) - 2, 10))
        )
    )
    if not (evaluative_restart or retrospective_restart):
        return False
    right_text = _compact_text("".join(m.surface for m in right))
    tokens = _sentence_dependencies(right_text)
    onset = next((token for token in tokens if token.start == 0), None)
    if onset is None:
        return False
    head = next((token for token in tokens if token.start == onset.head_start), None)
    if evaluative_restart:
        return bool(onset.relation in {"nsubj", "nsubj:pass"}
                    and head and head.part_of_speech == "ADJ")
    return bool(onset.relation == "det" and head
                and head.part_of_speech == "NOUN" and head.relation in {"obl", "advmod"})


def _is_compact_acknowledgement(
    morphemes: tuple[JapaneseMorpheme, ...],
    normalized_text: str,
) -> bool:
    return bool(
        len(normalized_text) <= 8
        and _is_complete_clause(morphemes)
        and any(
            morpheme.part_of_speech
            and morpheme.part_of_speech[0] == "動詞"
            and morpheme.dictionary_form == "分かる"
            for morpheme in morphemes
        )
    )


def _starts_first_person_agreement(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    surface_text = "".join(morpheme.surface for morpheme in morphemes)
    return bool(
        len(morphemes) >= 2
        and len(surface_text) <= 8
        and morphemes[0].part_of_speech
        and morphemes[0].part_of_speech[0] == "代名詞"
        and morphemes[0].dictionary_form in {"私", "僕", "俺"}
        and morphemes[1].part_of_speech[:2] == ("助詞", "係助詞")
        and morphemes[1].dictionary_form == "も"
    )


def _contains_first_person_subject(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    return any(
        morpheme.part_of_speech
        and morpheme.part_of_speech[0] == "代名詞"
        and morpheme.dictionary_form in {"私", "僕", "俺"}
        for morpheme in morphemes
    )


def _is_addressee_request(morphemes: tuple[JapaneseMorpheme, ...]) -> bool:
    return bool(
        _ends_with_conjunctive_particle_chain(morphemes)
        and morphemes[0].part_of_speech
        and morphemes[0].part_of_speech[0] == "名詞"
        and any(
            morpheme.part_of_speech
            and morpheme.part_of_speech[0] == "代名詞"
            and morpheme.dictionary_form in {"何", "どれ", "どこ", "誰"}
            for morpheme in morphemes[1:4]
        )
    )


def _starts_disclosure_restart(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    return bool(
        len(morphemes) >= 2
        and morphemes[0].dictionary_form == "実"
        and morphemes[1].part_of_speech[:2] == ("助詞", "係助詞")
        and morphemes[1].dictionary_form == "は"
    )


def _is_deictic_elliptical_subject(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    return bool(
        len(morphemes) <= 4
        and morphemes[0].part_of_speech
        and morphemes[0].part_of_speech[0] == "連体詞"
        and morphemes[-1].part_of_speech[:2] == ("助詞", "格助詞")
        and morphemes[-1].dictionary_form == "が"
    )


def _ends_with_negative_request(
    morphemes: tuple[JapaneseMorpheme, ...],
) -> bool:
    return bool(
        len(morphemes) >= 2
        and morphemes[-1].part_of_speech[:2] == ("助詞", "接続助詞")
        and morphemes[-1].dictionary_form == "で"
        and morphemes[-2].dictionary_form == "ない"
    )


def _repeats_addressee(
    left: tuple[JapaneseMorpheme, ...],
    right: tuple[JapaneseMorpheme, ...],
) -> bool:
    left_names = {
        morpheme.dictionary_form
        for morpheme in left
        if morpheme.part_of_speech[:2] == ("名詞", "固有名詞")
    }
    return bool(
        left_names
        and any(
            morpheme.dictionary_form in left_names
            for morpheme in right[:2]
        )
    )


def _append_comma(sentence: Sentence) -> Sentence:
    words = sentence.words
    if words:
        last = words[-1]
        words = (
            *words[:-1],
            Word(
                text=f"{_word_text(last)}、",
                time_range=last.time_range,
                confidence=last.confidence,
            ),
        )
    return Sentence(
        text=f"{sentence.text.rstrip()}、",
        time_range=sentence.time_range,
        words=words,
        asr_boundary_word_indexes=sentence.asr_boundary_word_indexes,
    )


__all__ = [
    "DEFAULT_SENTENCE_BOUNDARY_FINAL_SUFFIXES",
    "DEFAULT_SENTENCE_BOUNDARY_MIN_PAUSE_SECONDS",
    "DEFAULT_SENTENCE_BOUNDARY_TERMINAL_MARKS",
    "JapaneseSentenceBoundaryResolver",
]


def _classify_sentence_question(
    sentence: Sentence, analyzer: JapaneseMorphologicalAnalyzer,
    following: Sentence | None = None,
) -> bool:
    """Classify every completed sentence, including unsplit and final chunks."""
    if _ends_with_question_mark(sentence.text):
        return True
    morphemes = tuple(m for m in analyzer.analyze(_compact_text(sentence.text))
                      if m.part_of_speech[0] != "補助記号")
    if not morphemes:
        return False
    text = _compact_text(sentence.text)
    # Nominal confirmation and volitional self-talk share kana, but differ
    # in the preceding grammatical form.
    if text.endswith("かな") and len(morphemes) >= 3:
        host = morphemes[-3]
        if "意志推量形" in host.conjugation_form:
            return False
        if host.part_of_speech[0] == "名詞":
            return True
    response_follows = (following is not None
        and following.time_range.start_seconds - sentence.time_range.end_seconds <= 2
        and _compact_text(following.text).startswith(("そう", "うん", "はい", "ええ", "まあ", "ああ", "いや")))
    has_predicate = any(m.part_of_speech[0] in {"動詞", "形容詞", "助動詞"}
                        for m in morphemes)
    if not has_predicate:
        return False
    last = morphemes[-1]
    interrogative = _has_matrix_interrogative(morphemes)
    if last.part_of_speech[:2] == ("助詞", "終助詞"):
        if last.surface == "か":
            return True
        if last.surface == "の":
            # Explanatory no is a statement unless an interrogative or an
            # independently supported question boundary supplies evidence.
            explanatory = any(m.dictionary_form in {"思う", "考える"} for m in morphemes)
            surprised = any(m.part_of_speech[0] == "感動詞" for m in morphemes[:3])
            return interrogative or (sentence.is_question and not explanatory) or (surprised and not explanatory)
        if last.surface == "ね" and len(morphemes) >= 2 and morphemes[-2].surface == "よ":
            return True
    if sentence.is_question and _compact_text(sentence.text).endswith("かな"):
        return True
    if (last.surface == "でしょ" and last.dictionary_form == "です"
            and "意志推量形" in last.conjugation_form):
        return True
    if (text.endswith("んじゃない") and (response_follows
            or (morphemes[0].part_of_speech[0] == "感動詞"
                and morphemes[0].dictionary_form in {"うん", "はい", "ええ"}))):
        return True
    if (last.dictionary_form == "た" and "仮定形" in last.conjugation_form
            and len(morphemes) >= 3 and morphemes[-2].dictionary_form == "みる"
            and response_follows):
        return True
    embedded = any(m.dictionary_form in {"思う", "考える", "知る", "分かる", "わかる"}
                   for m in morphemes[-3:])
    # A conjectural ending such as でしょう can close a statement.
    # Matrix interrogatives still provide question evidence.
    if interrogative and not embedded and _is_complete_clause(morphemes):
        return True
    predicates = [m for m in morphemes if m.part_of_speech[0] == "動詞"]
    negative = (last.dictionary_form in {"ない", "ぬ"}
                or (last.dictionary_form == "た" and len(morphemes) > 1
                    and morphemes[-2].dictionary_form in {"ない", "ぬ"}))
    if negative and predicates:
        # Listener-directed requests and invitations without a question particle.
        if predicates[-1].dictionary_form in {"もらえる", "くれる", "くださる", "行く"}:
            return True
        if predicates[-1].dictionary_form == "言う" and any(m.surface == "って" for m in morphemes):
            return True
    if last.dictionary_form in {"良い", "いい", "よい"} and not any(
        m.dictionary_form in {"思う", "考える"} for m in morphemes
    ):
        return any(m.surface in {"で", "でも"} for m in morphemes[-4:-1])
    return False


def _has_matrix_interrogative(morphemes: tuple[JapaneseMorpheme, ...]) -> bool:
    """Keep indefinite pronouns and embedded questions out of matrix evidence."""
    forms = {"何", "どう", "どこ", "誰", "どちら", "いつ", "なぜ", "いかが"}
    for index, item in enumerate(morphemes):
        following = morphemes[index + 1:]
        colloquial_why = (
            item.surface == "なん" and item.part_of_speech[0] == "代名詞"
            and following and following[0].surface == "で"
            and following[0].part_of_speech[:2] == ("助詞", "格助詞")
        )
        if not colloquial_why and item.dictionary_form not in forms and item.surface not in forms:
            continue
        # Indefinite/free-choice forms: nani-ka, nani-mo, itsu-de-mo, etc.
        # A counter can intervene: 何 + 年 + も, 何 + 冊 + で + も.
        # Stop at grammatical counter/suffix units, not an arbitrary later も.
        if item.part_of_speech[:2] == ('名詞', '数詞'):
            counter_count = 0
            for counter in following:
                if ('助数詞可能' in counter.part_of_speech
                        or counter.part_of_speech[:2] == ('接尾辞', '名詞的')):
                    counter_count += 1
                else:
                    break
            following = following[counter_count:]
        if following and following[0].part_of_speech[0] == "助詞":
            if following[0].surface in {"か", "も", "でも"}:
                continue
            if (len(following) > 1 and following[0].surface == "で"
                    and following[1].surface == "も"):
                continue
        # A non-final interrogative/complementizer closes the local question;
        # its content cannot make the following matrix statement a question.
        if any(m.surface == "か" and m.part_of_speech[0] == "助詞"
               for m in following[:-1]):
            continue
        return True
    return False


def _independent_response_at(text, start, response, analyzer):
    """Validate both response edges and its grammatical role in full context."""
    cursor = 0
    at_start = None
    edges = {0}
    for item in analyzer.analyze(text):
        if cursor == start:
            at_start = item
        cursor += len(item.surface)
        edges.add(cursor)
    if start not in edges or start + len(response) not in edges or at_start is None:
        return False
    # A topic/case particle or a hearsay/modal stem belongs to the preceding
    # construction even if its spelling begins like an acknowledgement.
    return (at_start.part_of_speech[0] not in {"助詞", "助動詞"}
            and at_start.part_of_speech[:2] != ("名詞", "助動詞語幹"))


def _trailing_reaction_boundary(sentence, index, analyzer):
    """An ASR-marked independent reaction is not the previous turn's tail.

    Parse a closed prefix separately to avoid lexicalizing e.g. よ+この as
    よこ+の. Require a deictic nominal after that prefix, not any noun tail.
    No speaker identity is inferred from these structural clues.
    """
    if index not in sentence.asr_boundary_word_indexes:
        return False
    right = _compact_text(_words_text(sentence.words[index:]))
    analysis = analyzer.analyze(right)
    if not (len(analysis) == 1 and (
            analysis[0].part_of_speech[0] == '感動詞'
            or right in {'まあ', 'あら', 'えっ', 'へえ', 'わあ', 'ほう'})):
        return False
    for split in range(1, index):
        prefix = _compact_text(_words_text(sentence.words[:split]))
        parsed = analyzer.analyze(prefix)
        if not (parsed and parsed[-1].part_of_speech[:2] == ('助詞', '終助詞')
                and any(m.part_of_speech[0] == '動詞' for m in parsed)
                and _is_complete_clause(parsed)):
            continue
        nominal = _compact_text(_words_text(sentence.words[split:index]))
        nominal_analysis = analyzer.analyze(nominal)
        if (nominal_analysis and nominal_analysis[0].part_of_speech[0] == '連体詞'
                and nominal_analysis[-1].part_of_speech[0] == '名詞'
                and not any(m.part_of_speech[0] in {'動詞', '助動詞'} for m in nominal_analysis)):
            return True
    return False


def _split_short_response_turns(segments, analyzer):
    """Keep retained short responses separate when a preceding turn is complete.

    This changes boundaries only; words, order and audio times are preserved.
    """
    responses = ("よろしくお願いします", "わかりました", "分かりました",
                 "確かに", "なるほど", "そうですね", "そうだね", "了解",
                 "はい", "ええ", "うん")
    result = []
    for segment in segments:
        sentences = []
        for sentence in segment.sentences:
            words = sentence.words
            if len(words) < 2:
                sentences.append(sentence)
                continue
            boundaries = {0, len(words)}
            for index in range(1, len(words)):
                left = _words_text(words[:index])
                right = _compact_text(_words_text(words[index:]))
                response = next((r for r in responses if right.startswith(r)), None)
                if response is None:
                    if _trailing_reaction_boundary(sentence, index, analyzer):
                        boundaries.add(index)
                    continue
                if not _independent_response_at(
                    _compact_text(_words_text(words)), len(_compact_text(left)),
                    response, analyzer,
                ):
                    continue
                analysis = analyzer.analyze(_compact_text(left))
                if not analysis:
                    continue
                complete = _is_complete_clause(analysis)
                # A causal explanation may be followed by another person's
                # acknowledgement; quoted responses remain inside the clause.
                if not complete and not (response == "確かに" and left.endswith("から")):
                    continue
                if analysis[-1].surface in {"と", "って"}:
                    continue
                boundaries.add(index)
                if response == "確かに":
                    consumed = 0
                    for end in range(index, len(words)):
                        consumed += len(_word_text(words[end]))
                        if consumed == len(response):
                            boundaries.add(end + 1)
                            break
                        if consumed > len(response):
                            break
            if len(boundaries) == 2:
                sentences.append(sentence)
                continue
            positions = sorted(boundaries)
            for lo, hi in zip(positions, positions[1:]):
                part = _sentence_from_words(words[lo:hi],
                    asr_boundary_word_indexes=_slice_asr_boundaries(
                        sentence.asr_boundary_word_indexes, lo, hi))
                sentences.append(replace(part, anomaly_kinds=sentence.anomaly_kinds,
                    excluded_from_language_evaluation=sentence.excluded_from_language_evaluation))
        result.append(replace(segment, sentences=tuple(sentences),
                              text="".join(s.text for s in sentences)))
    return tuple(result)


def _unmarked_utterance_restart(left_text, right_text, analyzer, is_asr_boundary):
    """Recognize a confirmation followed by a separately framed utterance."""
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    reported = left_text.endswith("って")
    response = is_asr_boundary and right_text.startswith(_RESPONSE_STARTS)
    if not (reported or response):
        return None

    left = analyzer.analyze(left_text)
    right = analyzer.analyze(right_text)
    if len(left) < 2 or len(right) < 2:
        return None

    if (response and right[0].surface in _RESPONSE_STARTS
            and right[0].part_of_speech[:1] == ("感動詞",)
            and _is_complete_clause(left) and _is_complete_clause(right)
            and left[-1].dictionary_form == "た"
            and left[-2].dictionary_form == "ない"
            and any(m.part_of_speech[:2] == ("助詞", "準体助詞") for m in left[-5:])):
        return "asr_question_answer_transition"

    if (reported and left[-1].surface == "って"
            and left[-2].conjugation_type == "助動詞-ダ"
            and _is_complete_clause(left[:-1])
            and right[-1].dictionary_form == "どう"
            and any(m.part_of_speech[:2] == ("助詞", "係助詞") for m in right[:-1])
            and _has_morpheme_boundary_at(left_text + right_text, len(left_text), analyzer)):
        return "unmarked_confirmation_before_question"
    return None


def _conversation_restart_boundary(left_text, right_text, analyzer, left=None, right=None):
    """Find independently framed turns; this does not identify a speaker."""
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    if not left_text or not right_text or left_text[-1] not in {'ん', 'い', 'が', 'て'}:
        return False
    if analyzer is not None:
        left, right = analyzer.analyze(left_text), analyzer.analyze(right_text)
    if not left or len(right) < 2:
        return False
    if analyzer is not None and not _has_morpheme_boundary_at(left_text + right_text, len(left_text), analyzer):
        return False
    if _is_short_response(left_text, left):
        adverb_topic = (len(right) >= 3 and right[0].part_of_speech[:1] == ('副詞',)
                        and right[1].part_of_speech[:2] == ('助詞', '係助詞')
                        and right[2].part_of_speech[:1] == ('名詞',))
        nominal_topic = (len(right) >= 4 and right[0].part_of_speech[:1] == ('名詞',)
                         and right[1].part_of_speech[:2] == ('助詞', '格助詞')
                         and right[2].part_of_speech[:1] == ('名詞',)
                         and right[3].part_of_speech[:2] == ('助詞', '係助詞'))
        return ((adverb_topic or nominal_topic) and _starts_independent_clause(right)
                and (analyzer is None or not _has_cross_boundary_morphological_dependency(left_text, right_text, analyzer)))
    if (len(left) >= 2 and left[-1].surface == 'が'
            and left[-1].part_of_speech[:2] == ('助詞', '接続助詞')
            and left[-2].conjugation_type == '助動詞-デス'
            and right[0].surface == 'で' and right[1].surface == 'は'):
        return _is_complete_clause(right)
    if (len(left) >= 2 and left[-1].surface == 'て'
            and left[-1].part_of_speech[:2] == ('助詞', '接続助詞')):
        topic_question = (right[0].part_of_speech[:2] == ('名詞', '固有名詞')
                          and any(m.part_of_speech[:2] == ('助詞', '係助詞') for m in right[:4])
                          and (any(_is_interrogative_clause(right[:i]) for i in range(2, len(right) + 1))
                               or (any(m.dictionary_form in {'何', 'どう', 'どんな', 'どの', 'いつ'} for m in right)
                                   and any(m.surface == 'の' and m.part_of_speech[:1] == ('助詞',) for m in right[3:]))))
        discourse = (right[0].part_of_speech[:1] == ('代名詞',)
                     and right[1].part_of_speech[:2] == ('助詞', '格助詞')
                     and _is_complete_clause(right)
                     and left[-2].conjugation_type == '助動詞-マス')
        return topic_question or discourse
    return False


def _is_temporal_question_continuation(left, right):
    """A temporal noun frame is incomplete when its following clause asks what to do."""
    return bool(len(left) >= 2 and right
        and left[-1].part_of_speech[0] == "名詞"
        and left[-1].dictionary_form in {"とき", "時", "場合", "際"}
        and "連体形" in left[-2].conjugation_form
        and _is_interrogative_clause(right)
        and any(m.dictionary_form in {"何", "どう", "どんな", "どの", "いつ"}
                for m in right))


def _is_temporal_action_question_frame(left, right):
    """Recognize a temporal topic completed by an ordered action question."""
    if not left or not right or not _is_interrogative_clause(right):
        return False
    temporal_prefix = (
        len(left) >= 2
        and left[-1].dictionary_form in {"後", "あと"}
        and left[-2].surface in {"この", "その", "あの", "どの"}
    ) or left[-1].surface in {"その後", "この後", "あの後", "そのあと", "このあと", "あのあと"}
    if not temporal_prefix:
        return False
    first = 1 if right[0].surface in {"まず", "次に", "最初に", "先に"} else 0
    if first == 0:
        return False
    if first < len(right) and right[first].surface == "は":
        first += 1
    return first < len(right) and right[first].dictionary_form in {
        "何", "なに", "どこ", "どちら", "どれ", "誰", "だれ", "いつ", "どう",
    }


def _discourse_restart_reason(left, right):
    """Identify completed turns and conversational restarts, not speaker identities."""
    if not left or not right:
        return None
    complete = _is_complete_clause(left)
    conjunctive = left[-1].part_of_speech[:2] == ("助詞", "接続助詞")
    # Sentence-final particles close the matrix clause before a new temporal
    # adjunct; the adjunct's predicate remains with its own following clause.
    if (left[-1].part_of_speech[:2] == ("助詞", "終助詞")
            and len(right) >= 2 and right[0].part_of_speech[0] == "動詞"
            and "連体形" in right[0].conjugation_form
            and right[1].dictionary_form in {"とき", "時", "場合", "際"}):
        return "final_particle_temporal_clause_restart"
    # An acknowledgement plus negative confirmation is complete before the
    # next independent explanation, even without an ASR pause.
    if (complete and left[0].part_of_speech[0] == "感動詞"
            and "".join(m.surface for m in left).endswith("んじゃない")
            and _starts_independent_clause(right) and _is_complete_clause(right)):
        return "acknowledgement_confirmation_explanation"

    label = _leading_number_and_body("".join(m.surface for m in right))
    if complete and label is not None and label[1] == "番":
        return "completed_clause_next_question_label"
    # A deictic subject introducing an explanation starts its own clause.
    if (complete and len(right) > 1
            and right[0].part_of_speech[0] == "代名詞"
            and right[0].dictionary_form in {"これ", "それ", "あれ"}
            and right[1].part_of_speech[0] == "名詞"
            and any(m.part_of_speech[0] in {"動詞", "形容詞", "助動詞"} for m in right[1:])):
        return "completed_clause_deictic_restart"
    # A contrastive first-person topic after a suspended clause is a new turn
    # candidate, even when ASR failed to leave a pause.
    if (conjunctive and left[-1].dictionary_form == "し" and len(right) > 1
            and right[0].part_of_speech[0] == "代名詞"
            and right[0].dictionary_form in {"私", "わたし", "僕", "俺", "私たち"}
            and right[1].part_of_speech[:2] == ("助詞", "係助詞")):
        return "suspended_clause_contrastive_topic"
    # A short acknowledgement followed by a listener-directed te-final phrase.
    if (conjunctive and right[0].dictionary_form == "そう"
            and right[0].part_of_speech[0] in {"副詞", "感動詞"}
            and len(right) >= 3 and right[-1].part_of_speech[:2] == ("助詞", "終助詞")
            and right[-2].part_of_speech[:2] == ("助詞", "接続助詞")
            and right[-2].dictionary_form == "て"):
        return "suspended_clause_acknowledgement_request"
    if (conjunctive and right[0].part_of_speech[0] == "連体詞"
            and right[0].dictionary_form in {"そんな", "そういう"}
            and any(m.dictionary_form in {"ない", "ぬ"} for m in right[:5])
            and _is_complete_clause(right)):
        return "suspended_clause_negative_response"
    # Elliptical refusal followed by an additive independent explanation.
    if (left[-1].part_of_speech[0] == "副詞" and left[-1].dictionary_form == "ちょっと"
            and len(right) > 2 and right[0].dictionary_form == "それ"
            and right[1].dictionary_form == "に"
            and right[2].part_of_speech[0] in {"名詞", "代名詞"}):
        return "elliptical_refusal_additive_restart"
    return None


def _paused_topic_question_restart(left_text, left, right):
    """An interrupted connective clause can precede a new topical question."""
    if len(left) < 2 or len(right) < 4:
        return False
    if any(left_text.count(a) > left_text.count(b) for a, b in (("「", "」"), ("『", "』"))):
        return False
    if (left[-1].surface not in {"て", "で"}
            or left[-1].part_of_speech[:2] != ("助詞", "接続助詞")
            or left[-2].part_of_speech[0] not in {"動詞", "形容詞", "助動詞"}):
        return False
    if (right[0].part_of_speech[0] != "代名詞" or right[1].surface != "は"
            or right[1].part_of_speech[:2] != ("助詞", "係助詞")
            or right[2].surface not in {"いつ", "どこ", "誰", "だれ", "何", "なに", "どう"}):
        return False
    # An embedded question or quoted thought has material after its particles.
    ending = len(right)
    while ending > 3 and right[ending - 1].part_of_speech[0] == "補助記号":
        ending -= 1
    first_particle = ending
    while first_particle > 3 and right[first_particle - 1].part_of_speech[:2] == ("助詞", "終助詞"):
        first_particle -= 1
    return (first_particle > 3
            and any(m.surface == "か" for m in right[first_particle:ending])
            and _is_complete_clause(right[:first_particle]))


def _question_label_before_scene(left_text, right_text, right):
    """Recognize a detached exam label followed by scene narration."""
    label = _leading_number_and_body(left_text)
    return bool(
        label and label[0] > 0 and label[1] == "番"
        and right and right[0].part_of_speech[0] in {"名詞", "代名詞"}
        and right_text.rstrip("。").endswith("話しています")
        and any(m.surface == "が" and m.part_of_speech[:2] == ("助詞", "格助詞")
                for m in right)
    )


def _split_discourse_restarts(segments, analyzer):
    result = []
    decisions = []
    for segment in segments:
        sentences = []
        for sentence_index, sentence in enumerate(segment.sentences):
            words = sentence.words
            if len(words) < 2:
                sentences.append(sentence)
                continue
            full_text = _compact_text(_words_text(words))
            asr_boundaries = _asr_boundary_word_indexes(sentence)
            edges = {0}; cursor = 0
            for m in analyzer.analyze(full_text):
                cursor += len(m.surface); edges.add(cursor)
            cuts = [0]
            for index in range(1, len(words)):
                left_text = _compact_text(_words_text(words[cuts[-1]:index]))
                offset = len(_compact_text(_words_text(words[:index])))
                if offset not in edges:
                    continue
                right_text = _compact_text(_words_text(words[index:]))
                left_analysis = analyzer.analyze(left_text)
                right_analysis = analyzer.analyze(right_text)
                reason = _discourse_restart_reason(left_analysis, right_analysis)
                if reason is None and _contextual_discourse_restart(left_text, right_text, left_analysis, right_analysis):
                    reason = "contextual_independent_discourse_clause"
                if reason is None and _independent_clause_joint_root(left_text, right_text, left_analysis, right_analysis):
                    reason = "independent_clause_joint_root"
                if (reason is None and index in asr_boundaries
                        and _word_gap_seconds(words[index - 1], words[index])
                        >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds
                        and _copular_causal_discourse_restart(right_text, left_analysis, right_analysis)):
                    reason = "paused_copular_causal_discourse_restart"
                if (reason is None
                        and _effective_word_gap_seconds(words[index - 1], words[index])
                        >= DEFAULT_SENTENCE_BOUNDARY_CONFIG.min_pause_seconds
                        and _paused_topic_question_restart(left_text, left_analysis, right_analysis)):
                    reason = "paused_topic_question_restart"
                if (reason is None and cuts[-1] == 0 and index in asr_boundaries
                        and not any(edge < index for edge in asr_boundaries)
                        and _question_label_before_scene(left_text, right_text, right_analysis)):
                    reason = "question_label_before_scene"
                if reason is None:
                    continue
                # A quoted response is content within the surrounding clause.
                if right_text.endswith(("と言った", "って言った")):
                    continue
                cuts.append(index)
                decisions.append(SentenceBoundaryDecision(
                    segment_position=segment.position, sentence_index=sentence_index,
                    word_index=index-1, gap_seconds=max(0., _word_gap_seconds(words[index-1], words[index])),
                    reason=reason, left_text=left_text, right_text=right_text))
            if len(cuts) == 1:
                sentences.append(sentence)
                continue
            cuts.append(len(words))
            for lo, hi in zip(cuts, cuts[1:]):
                part = _sentence_from_words(words[lo:hi],
                    asr_boundary_word_indexes=_slice_asr_boundaries(sentence.asr_boundary_word_indexes, lo, hi))
                sentences.append(replace(part, anomaly_kinds=sentence.anomaly_kinds,
                    excluded_from_language_evaluation=sentence.excluded_from_language_evaluation,
                    learning_words_suppressed=sentence.learning_words_suppressed))
        result.append(replace(segment, text="".join(s.text for s in sentences), sentences=tuple(sentences)))
    return tuple(result), tuple(decisions)


def _copular_causal_discourse_restart(right_text, left, right):
    """Recognize a paused discourse restart without inferring speaker identity."""
    if (len(left) < 2 or len(right) < 2
            or not _ends_with_causal_connective_clause(left)
            or left[-2].part_of_speech[:1] != ("助動詞",)
            or left[-2].conjugation_type not in {"助動詞-デス", "助動詞-ダ"}
            or right[0].part_of_speech[:1] != ("接続詞",)
            or not _is_complete_clause(right)):
        return False
    tokens = _sentence_dependencies(_compact_text(right_text))
    return bool(tokens and tokens[0].relation in {"cc", "discourse"}
                and tokens[0].part_of_speech in {"CCONJ", "SCONJ", "ADV"}
                and any(t.relation == "ROOT" and t.part_of_speech in {"VERB", "ADJ"}
                        and t.start >= len(right[0].surface) for t in tokens))


def _detached_comparative_topic(left_text, right_text, left, right):
    """A bare modified N can precede an adjunct and a counterpart NとV.

    Require the repeated nominal head in a real case relation to a later
    predicate. A nominal ending or a pause alone does not justify joining.
    This does not cover every omitted-particle topic.
    """
    if not left or not right or left[-1].part_of_speech[:2] != ('名詞', '普通名詞'):
        return False
    if not any(m.surface == 'の' and m.part_of_speech[0] == '助詞' for m in left[:-1]):
        return False
    if any(m.surface in {'は', 'が', 'を'} and m.part_of_speech[0] == '助詞' for m in left[:-1]):
        return False
    if any(m.part_of_speech[0] in {'動詞', '助動詞'} for m in left[:-1]):
        return False
    if not _is_complete_clause(right) or _starts_cross_segment_response(right_text, right):
        return False
    tokens = _sentence_dependencies(right_text)
    by_start = {t.start: t for t in tokens}
    for token in tokens:
        if right_text[token.start:token.end] != left[-1].surface or token.relation not in {'obj', 'obl'}:
            continue
        head = by_start.get(token.head_start)
        if head and head.part_of_speech == 'VERB' and head.start > token.end and any(
                t.head_start == token.start and t.relation == 'case'
                and right_text[t.start:t.end] == 'と' for t in tokens):
            return True
    return False


def _is_nominal_predicate_continuation(left, right):
    """A modified nominal topic can finish in a following bare predicate."""
    return bool(len(left) >= 3 and right
        and left[-1].part_of_speech[:2] == ("名詞", "普通名詞")
        and any("連体形" in m.conjugation_form
                and m.part_of_speech[0] in {"動詞", "助動詞"} for m in left[:-1])
        and right[0].part_of_speech[:2] == ("動詞", "一般")
        and not any(m.part_of_speech[0] in {"感動詞", "接続詞"} for m in right[:2]))


@lru_cache(maxsize=512)
def _sentence_dependencies(text):
    from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
    return GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text)


def _independent_predicates_with_distinct_roots(left_text, right_text, analyzer):
    """Separate complete predicates only when the joint parse has distinct roots."""
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    if not left_text or not right_text:
        return False
    left = analyzer.analyze(left_text)
    if not left:
        return False
    if not _has_polite_or_imperative_final(left):
        return False
    return _distinct_root_parse(left_text, right_text)


def _has_polite_or_imperative_final(morphemes):
    if not morphemes:
        return False
    last = morphemes[-1]
    return bool(
        (last.part_of_speech[:1] == ("助動詞",)
         and last.conjugation_type == "助動詞-マス"
         and "終止形" in last.conjugation_form)
        or (last.part_of_speech[:1] == ("動詞",)
            and "命令形" in last.conjugation_form)
    )


def _closed_clause_restart(left_text, right_text, analyzer):
    """A closed polite/final-particle clause followed by its own complete root.

    This requires joint syntactic evidence, not a weak-pause exception for a
    suffix. Attached quotes, complements and connectives must remain joined.
    """
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    left = analyzer.analyze(left_text)
    right = analyzer.analyze(right_text)
    if (not left or not right or not _starts_independent_clause(right)
            or not (_is_complete_clause(right) or "命令形" in right[-1].conjugation_form)):
        return False
    core = list(left)
    final_particles = False
    while core and core[-1].part_of_speech[:2] == ("助詞", "終助詞"):
        final_particles = True
        core.pop()
    if not core or not _is_complete_clause(tuple(core)):
        return False
    polite = any(m.conjugation_type in {"助動詞-デス", "助動詞-マス"} for m in core[-3:])
    if not (polite or final_particles):
        return False
    if not _has_morpheme_boundary_at(left_text + right_text, len(left_text), analyzer):
        return False
    return _distinct_root_parse(left_text, right_text, allow_nominal=True)


def _distinct_root_parse(left_text, right_text, *, allow_nominal=False):
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    tokens = _sentence_dependencies(left_text + right_text)
    offset = len(left_text)
    marker = next((token for token in tokens if token.end == offset), None)
    if marker is None:
        return False
    following = next((token for token in tokens if token.start == offset), None)
    if following is None or (
        following.relation in {"aux", "mark", "fixed", "case"}
        and following.head_start < offset
    ):
        return False
    by_start = {token.start: token for token in tokens}
    seen = set()
    while marker.start not in seen and marker.head_start != marker.start:
        seen.add(marker.start)
        marker = by_start.get(marker.head_start)
        if marker is None or marker.start >= offset:
            return False
    def predicate_root(token, begin, end):
        return (token.relation == "ROOT" and begin <= token.start < end
                and (token.part_of_speech in {"VERB", "ADJ"}
                     or (allow_nominal and token.part_of_speech in {"NOUN", "PROPN"}
                         and any(child.head_start == token.start and child.relation == "cop"
                                 and child.part_of_speech == "AUX" and child.end <= end
                                 for child in tokens))))

    if not allow_nominal:
        return bool(predicate_root(marker, 0, offset)
                    and any(predicate_root(token, offset, len(left_text + right_text)) for token in tokens))
    # Follow the first right-hand token to its own root, not an unrelated root
    # later in the segment. A dependency back into the left clause is a veto.
    seen = set()
    right_root = following
    while right_root.start not in seen and right_root.head_start != right_root.start:
        seen.add(right_root.start)
        right_root = by_start.get(right_root.head_start)
        if right_root is None or right_root.start < offset:
            return False
    # A bare temporal/adverbial explanation after a courtesy can remain one
    # utterance even if the parser assigns two roots. Require an explicitly
    # case/topic-marked argument on the right, not just another predicate.
    framed = any(
        token.start >= offset and token.relation in {"nsubj", "csubj", "obj", "obl", "dislocated"}
        and any(child.head_start == token.start and child.start >= offset
                and child.relation == "case" and child.part_of_speech in {"ADP", "PART"}
                for child in tokens)
        for token in tokens
    )
    return bool(predicate_root(marker, 0, offset)
                and predicate_root(right_root, offset, len(left_text + right_text)) and framed)


def _first_independent_clause_prefix(sentence, analyzer):
    """Find the first completed clause when an ASR segment contains several."""
    words = sentence.words
    for count in range(1, len(words)):
        prefix_text = _compact_text(_words_text(words[:count]))
        suffix_text = _compact_text(_words_text(words[count:]))
        prefix = analyzer.analyze(prefix_text)
        suffix = analyzer.analyze(suffix_text)
        if (prefix and suffix and _is_complete_clause(prefix)
                and _starts_independent_clause(suffix)
                and not (
                    (contextual := _contextual_right_morpheme(prefix_text, suffix_text, analyzer))
                    and _is_functional_continuation(contextual)
                )
                and _is_valid_prefix_partition(
                    prefix, suffix,
                    has_morpheme_boundary=_has_morpheme_boundary_at(
                        prefix_text + suffix_text, len(prefix_text), analyzer),
                )
                and not _next_single_character_extends_inflection(
                    prefix_text, words[count], analyzer)):
            return count
    return len(words)


def _contextual_continuation_dependency(left_text, right_text, left, right):
    """Require an unresolved grammatical frame and a head across the ASR edge."""
    if not left or not right:
        return False
    argument_tail = left[-1].part_of_speech[:2] == ("助詞", "格助詞")
    question_tail = (left[-1].part_of_speech[:2] == ("助詞", "接続助詞")
                     and _is_interrogative_clause(right))
    if not (argument_tail or question_tail):
        return False
    offset = len(left_text)
    tokens = _sentence_dependencies(left_text + right_text)
    by_start = {t.start: t for t in tokens}
    # The boundary marker itself must attach to the cross-boundary head;
    # unrelated earlier dependencies do not establish continuation.
    marker = next((t for t in tokens if t.end == offset), None)
    if marker is None:
        return False
    governor = by_start.get(marker.head_start)
    if governor is None:
        return False
    head = by_start.get(governor.head_start)
    if not head or head.start < offset:
        return False
    if argument_tail:
        return (marker.relation == "case" and governor.relation in {"obj", "obl", "nsubj"}
                and head.part_of_speech in {"VERB", "ADJ"})
    return marker.relation == "mark" and governor.relation == "advcl" and head.relation == "ROOT"


def _contextual_discourse_restart(left_text, right_text, left, right):
    """Distinguish an independent discourse onset from an attached connective.

    Only POS/dependency roles supply candidates; no surface phrase is a rule.
    A fresh parse of the following clause distinguishes discourse pronouns
    from instrumental arguments and copular connectives from auxiliaries.
    """
    if not left or len(right) < 3 or not _is_complete_clause(right):
        return False
    if any(left_text.count(a) > left_text.count(b) for a, b in (("「", "」"), ("『", "』"))):
        return False
    complete = _is_complete_clause(left)
    elliptical = (left[-1].part_of_speech[:2] == ("助詞", "接続助詞")
                  and any(m.part_of_speech[0] in {"動詞", "形容詞"} for m in left[:-1]))
    if not (complete or elliptical):
        return False
    first = right[0].part_of_speech[0]
    conjunction = first == "接続詞"
    copular_onset = (first == "助動詞" and right[0].conjugation_type == "助動詞-ダ"
                     and right[1].part_of_speech[:2] == ("助詞", "接続助詞"))
    deictic_onset = first == "代名詞" and right[1].part_of_speech[:2] == ("助詞", "格助詞")
    if not (conjunction or copular_onset or deictic_onset):
        return False
    if conjunction or copular_onset or deictic_onset:
        full = _sentence_dependencies(left_text + right_text)
        onset = next((t for t in full if t.start == len(left_text)), None)
        if deictic_onset and onset is not None and onset.relation in {"obl", "obj", "nsubj"}:
            return False
        if onset is None or (onset.relation in {"mark", "aux", "case", "fixed"}
                             and onset.head_start < len(left_text)):
            return False
    tokens = _sentence_dependencies(right_text)
    if not tokens or tokens[0].relation not in {"cc", "discourse", "dep"}:
        return False
    return any(t.relation == "ROOT" and t.start >= len(right[0].surface) + len(right[1].surface)
               for t in tokens)


def _independent_clause_joint_root(left_text, right_text, left, right):
    """Detect independent clauses using joint dependency analysis.
    
    Unlike _contextual_discourse_restart, this function works when both sides
    are complete clauses and the joint parse shows distinct root structures.
    This handles cases where the right side doesn't start with a strong
    independent marker but still forms an independent clause.
    
    Returns True when:
    1. Both left and right are complete clauses
    2. Right side does not start with punctuation
    3. Left side does not start with a numeric morpheme (enumeration context)
    4. Right side does not start with an adnominal determiner (anaphoric reference)
    5. Joint parse shows distinct root structures (via _distinct_root_parse)
    """
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    if not left_text or not right_text:
        return False
    
    # Both sides must be complete clauses
    if not _is_complete_clause(left) or not _is_complete_clause(right):
        return False
    
    # Check for balanced quotation marks (same as contextual_discourse_restart)
    if any(left_text.count(a) > left_text.count(b) for a, b in (("「", "」"), ("『", "』"))):
        return False
    
    # Right side must not start with punctuation (indicates split at wrong boundary)
    if right_text[0] in ("、", "。", "「", "『", "（", "）", "」", "』"):
        return False
    
    # Left side must not start with a numeric morpheme (enumeration context:
    # splitting would separate enumeration label from its content)
    if left and _is_numeric_morpheme(left[0]):
        return False
    
    # Right side must not start with an adnominal determiner (連体詞 such as
    # この/その/あれ: these require an antecedent, indicating the right side
    # depends on the left rather than forming an independent clause)
    if right and right[0].part_of_speech[:1] == ("連体詞",):
        return False
    
    # Use joint dependency analysis to check for distinct roots
    return _distinct_root_parse(left_text, right_text)


def _independent_polite_question_restart(left_text, right_text, left, right):
    """Recognize a complete polite question before a separately framed clause.

    The joint parser can mislabel an independent question as an embedded
    adverbial. Require an independently rooted question and a following
    temporal topic or comparative adverbial with its own predicate; this
    signals a sentence boundary, not a speaker identity.
    """
    left_text, right_text = _compact_text(left_text), _compact_text(right_text)
    if (len(left) < 2 or len(right) < 2
            or left[-1].part_of_speech[:2] != ("助詞", "終助詞")
            or left[-1].dictionary_form != "か"
            or left[-2].part_of_speech[:1] != ("助動詞",)
            or left[-2].conjugation_type not in {"助動詞-デス", "助動詞-マス"}):
        return False
    temporal_topic = bool(
        right[0].part_of_speech[:3] == ("名詞", "普通名詞", "副詞可能")
        and right[1].part_of_speech[:2] == ("助詞", "係助詞")
    )
    comparative_frame = bool(
        len(right) >= 3 and right[0].part_of_speech[:1] == ("動詞",)
        and right[1].conjugation_type == "助動詞-タ"
        and right[2].part_of_speech[:2] == ("助詞", "格助詞")
    )
    if not (temporal_topic or comparative_frame):
        return False
    left_tokens = _sentence_dependencies(left_text)
    marker = next((t for t in left_tokens if t.end == len(left_text) and t.relation == "mark"), None)
    root = next((t for t in left_tokens if marker and t.start == marker.head_start
                 and t.relation == "ROOT" and t.part_of_speech in {"VERB", "ADJ", "NOUN"}), None)
    if root is None:
        return False
    right_tokens = _sentence_dependencies(right_text)
    return any(t.relation == "ROOT" and t.part_of_speech in {"VERB", "ADJ", "NOUN"}
               for t in right_tokens)


def _crosses_conjectural_copula(
    left_text: str, right_text: str, analyzer: JapaneseMorphologicalAnalyzer
) -> bool:
    """Keep a conjectural copula together even when alignment splits it."""
    left, right = _compact_text(left_text), _compact_text(right_text)
    if not any(
        left.endswith(form[:index]) and right.startswith(form[index:])
        for form in ("でしょう", "だろう")
        for index in range(1, len(form))
    ):
        return False

    offset = len(left)
    start = 0
    for item in analyzer.analyze(left + right):
        end = start + len(item.surface)
        if start < offset < end:
            return (
                item.surface in {"でしょう", "だろう"}
                and item.conjugation_type in {"助動詞-デス", "助動詞-ダ"}
                and item.conjugation_form == "意志推量形"
            )
        if end >= offset:
            break
        start = end
    return False


def _crosses_sentence_final_particle_chain(left_text, right_text, analyzer):
    """Keep a sentence-final expression intact across aligned word edges."""
    left, right = _compact_text(left_text), _compact_text(right_text)
    text = left + right
    offset = len(left)
    conjecture_start = left.rfind("か", max(0, offset - len("かもしれません") + 1))
    inside_conjecture = conjecture_start >= 0 and text.startswith(
        ("かもしれない", "かもしれません"), conjecture_start
    )
    particle_edge = left.endswith(("か", "かも", "よ")) and right.startswith(
        ("な", "し", "ね", "い", "よ", "も")
    )
    elongated_edge = left.endswith(("かな", "かね")) and right.startswith(("あ", "ぁ", "え", "ぇ", "ー"))
    if not (inside_conjecture or particle_edge or elongated_edge):
        return False

    start = 0
    previous = None
    previous_start = None
    for token in analyzer.analyze(text):
        end = start + len(token.surface)
        pos = token.part_of_speech[:2]
        if (inside_conjecture and start == conjecture_start + 1
                and previous_start == conjecture_start and previous.surface == "か"
                and previous.part_of_speech[:2] == ("助詞", "副助詞")
                and token.surface == "も" and pos == ("助詞", "係助詞")):
            return True
        if start < offset < end and not inside_conjecture:
            return pos == ("助詞", "終助詞") and (
                token.surface == "かしら" or (
                    previous is not None and previous.surface == "か"
                    and previous.part_of_speech[:2] == ("助詞", "終助詞")
                    and token.surface in {"なあ", "なぁ", "なー", "ねえ", "ねぇ", "ねー"}
                )
            )
        if start == offset and previous is not None:
            before_pos = previous.part_of_speech[:2]
            if previous.surface == "か":
                return (
                    before_pos == ("助詞", "終助詞") and pos == ("助詞", "終助詞")
                    and token.surface in {"な", "ね", "い", "よ", "なあ", "なぁ", "なー", "ねえ", "ねぇ", "ねー"}
                ) or (
                    before_pos == ("助詞", "副助詞")
                    and pos == ("助詞", "係助詞") and token.surface == "も"
                )
            if pos == ("助詞", "終助詞"):
                return (
                    previous.surface == "も" and before_pos == ("助詞", "係助詞")
                    and left.endswith("かも") and token.surface in {"な", "ね"}
                ) or (
                    previous.surface == "よ" and before_pos == ("助詞", "終助詞")
                    and token.surface in {"ね", "ねえ", "ねぇ", "ねー"}
                )
            return False
        previous, previous_start = token, start
        start = end
    return False


def _crosses_fixed_auxiliary_chain(left_text: str, right_text: str) -> bool:
    """A particle heading a fixed verbal/auxiliary chain is not a question end.

    For example, the dependencies of conjectural auxiliaries attach the
    following particle, verb and auxiliaries to the same fixed-expression
    head. A standalone question followed by conditional もし has no such
    connection. Keep explicit terminal punctuation authoritative.
    """
    left = _compact_text(left_text)
    right = _compact_text(right_text)
    offset = len(left)
    tokens = _sentence_dependencies(left + right)
    head = next((token for token in tokens
                 if token.end == offset and token.part_of_speech in {"PART", "ADP"}), None)
    if head is None:
        return False
    following = tuple(token for token in tokens
                      if token.start >= offset and token.relation == "fixed"
                      and token.head_start == head.start)
    return (
        any(token.start == offset and token.part_of_speech == "ADP" for token in following)
        and any(token.part_of_speech == "VERB" for token in following)
        and any(token.part_of_speech == "AUX" for token in following)
    )


def _embedded_question_dependency(left_text, right_text):
    """Keep a marked subordinate predicate with its governing matrix clause."""
    tokens = _sentence_dependencies(left_text + right_text)
    offset = len(left_text)
    hosts = {t.head_start for t in tokens if t.end == offset and t.relation == "mark"}
    return any(t.start in hosts and t.relation in {"advcl", "ccomp", "obj", "csubj"}
               and t.head_start >= offset for t in tokens)


def _independent_polite_question_before_predicate(left_text, right_text):
    """Use independent parses only when the joint parse does not embed the question."""
    if not left_text or not right_text or _embedded_question_dependency(left_text, right_text):
        return False
    left = _sentence_dependencies(left_text)
    right = _sentence_dependencies(right_text)
    joined = _sentence_dependencies(left_text + right_text)
    roots = [t for t in left if t.relation == "ROOT" and t.part_of_speech in {"VERB", "ADJ"}]
    if len(roots) != 1:
        return False
    root = roots[0]
    marker = next((t for t in left if t.end == len(left_text) and t.relation == "mark"
                   and t.head_start == root.start), None)
    finite = any(t.part_of_speech == "AUX" and t.end <= marker.start
                 for t in left) if marker else False
    if not marker or not finite:
        return False
    if not any(t.relation == "ROOT" and t.part_of_speech in {"VERB", "ADJ"} for t in right):
        return False
    if not any(t.part_of_speech == "AUX" for t in right):
        return False
    joint_root = next((t for t in joined if t.start == root.start and t.end == root.end), None)
    return bool(joint_root and joint_root.relation in {"ROOT", "dep", "parataxis"})
