from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

from jp_learning_platform.domain import (
    Segment,
    Sentence,
    TimeRange,
    Word,
)
from jp_learning_platform.infrastructure.homophone_resolver import (
    BertHomophoneResolver,
    BertMaskedLanguageHomophoneCandidateGenerator,
    HomophoneLanguageModelCandidate,
    HomophoneReplacementScoringRequest,
    HomophoneTarget,
    SudachiReadingAnalyzer,
    _AcceptedChange,
    _AnalyzedMorpheme,
    _VocabularyPiece,
    _apply_word_changes_and_boundaries,
    _context_probe_verification,
    _inflected_surface_from_lemma,
    _plausible_asr_reading_variant,
    _reject_document_conflicts,
    _unambiguous_confirmed_replacements,
)
from jp_learning_platform.workflow import (
    HomophoneCandidateScore,
    HomophoneResolutionDecision,
    HomophoneResolutionRequest,
)


_NOUN_POS = ("名詞", "普通名詞", "サ変可能", "*", "*", "*")
_GENERAL_NOUN_POS = ("名詞", "普通名詞", "一般", "*", "*", "*")
_PERSON_NAME_POS = ("名詞", "固有名詞", "人名", "姓", "*", "*")


def test_word_change_remaps_asr_boundaries_after_multi_word_replacement() -> None:
    words = (
        Word("前", TimeRange(0.0, 0.1), 0.9),
        Word("年", TimeRange(0.1, 0.2), 0.9),
        Word("賞", TimeRange(0.2, 0.3), 0.9),
        Word("後", TimeRange(0.3, 0.4), 0.9),
    )

    resolved_words, boundaries = _apply_word_changes_and_boundaries(
        words,
        (
            _AcceptedChange(
                start=1,
                end=3,
                original_text="年賞",
                selected_text="年商",
            ),
        ),
        (1, 2, 3),
    )

    assert tuple(word.text for word in resolved_words) == ("前", "年商", "後")
    assert boundaries == (1, 2)


def test_word_change_drops_boundary_inside_sentence_initial_replacement() -> None:
    words = (
        Word("年", TimeRange(0.0, 0.1), 0.9),
        Word("賞", TimeRange(0.1, 0.2), 0.9),
        Word("後", TimeRange(0.2, 0.3), 0.9),
    )

    resolved_words, boundaries = _apply_word_changes_and_boundaries(
        words,
        (
            _AcceptedChange(
                start=0,
                end=2,
                original_text="年賞",
                selected_text="年商",
            ),
        ),
        (1, 2),
    )

    assert tuple(word.text for word in resolved_words) == ("年商", "後")
    assert boundaries == (1,)


@dataclass(slots=True)
class FakeAnalyzer:
    tokens: dict[str, tuple[tuple[str, str, tuple[str, ...]], ...]]
    single_tokens: dict[str, tuple[str, tuple[str, ...]]]

    def analyze(self, text: str) -> tuple[_AnalyzedMorpheme, ...]:
        result: list[_AnalyzedMorpheme] = []
        for surface, reading, part_of_speech in self.tokens.get(text, ()):
            start = text.index(surface)
            result.append(
                _AnalyzedMorpheme(
                    surface=surface,
                    reading=reading,
                    part_of_speech=part_of_speech,
                    start=start,
                    end=start + len(surface),
                )
            )
        return tuple(result)

    def analyze_single_token(self, text: str) -> _AnalyzedMorpheme | None:
        item = self.single_tokens.get(text)
        if item is None:
            return None

        reading, part_of_speech = item
        return _AnalyzedMorpheme(
            surface=text,
            reading=reading,
            part_of_speech=part_of_speech,
            start=0,
            end=len(text),
        )


@dataclass(slots=True)
class FakeCandidateGenerator:
    candidates: dict[str, tuple[HomophoneLanguageModelCandidate, ...]]
    scores: dict[str, float | None]
    seen_targets: list[HomophoneTarget] = field(default_factory=list)

    def candidates_for(
        self,
        sentence_text: str,
        target: HomophoneTarget,
    ) -> tuple[HomophoneLanguageModelCandidate, ...]:
        self.seen_targets.append(target)
        return self.candidates.get(target.text, ())

    def score_for(
        self,
        sentence_text: str,
        target: HomophoneTarget,
        replacement_text: str,
    ) -> float | None:
        return self.scores.get(replacement_text)


@dataclass(slots=True)
class PrefilterCandidateGenerator(FakeCandidateGenerator):
    original_scores: dict[str, float | None] = field(default_factory=dict)
    vocabulary_ranks: dict[str, float] = field(default_factory=dict)
    inflected_candidates: dict[str, tuple[str, ...]] = field(default_factory=dict)
    shadow_score_batches: list[
        tuple[HomophoneReplacementScoringRequest, ...]
    ] = field(default_factory=list)
    context_probe_batches: list[
        tuple[HomophoneReplacementScoringRequest, ...]
    ] = field(default_factory=list)

    def lexical_candidates_for(self, target: HomophoneTarget) -> tuple[str, ...]:
        return tuple(candidate.text for candidate in self.candidates.get(target.text, ()))

    def original_scores_for(
        self,
        sentence_text: str,
        targets: tuple[HomophoneTarget, ...],
    ) -> tuple[float | None, ...]:
        return tuple(self.original_scores.get(target.text) for target in targets)

    def vocabulary_rank_for(self, text: str) -> float:
        return self.vocabulary_ranks.get(text, 0.0)

    def inflected_lexical_candidates_for(
        self,
        target: HomophoneTarget,
    ) -> tuple[str, ...]:
        return self.inflected_candidates.get(target.text, ())

    def scores_for_replacements(
        self,
        requests: tuple[HomophoneReplacementScoringRequest, ...],
    ) -> tuple[tuple[float | None, ...], ...]:
        self.shadow_score_batches.append(requests)
        return tuple(
            tuple(self.scores.get(replacement) for replacement in request.replacements)
            for request in requests
        )

    def context_probe_scores_for_replacements(
        self,
        requests: tuple[HomophoneReplacementScoringRequest, ...],
    ) -> tuple[tuple[tuple[tuple[float, ...], tuple[float, ...]], ...], ...]:
        self.context_probe_batches.append(requests)
        return tuple(
            tuple(
                ((0.1,), (0.1,)) if index == 0 else ((0.2,), (0.2,))
                for index, _replacement in enumerate(request.replacements)
            )
            for request in requests
        )


def _request(segment: Segment) -> HomophoneResolutionRequest:
    return HomophoneResolutionRequest(
        source_path=Path("lesson.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=(segment,),
    )


def _segment(text: str) -> Segment:
    word = Word(
        text="懲戒",
        time_range=TimeRange(0.2, 0.8),
        confidence=0.7,
    )
    sentence = Sentence(
        text=text,
        time_range=TimeRange(0.0, 1.0),
        words=(word,),
    )
    return Segment(
        position=0,
        text=text,
        time_range=TimeRange(0.0, 1.0),
        sentences=(sentence,),
    )


def _resolver(
    candidates: tuple[HomophoneLanguageModelCandidate, ...],
    *,
    original_score: float | None = 0.1,
    candidate_score: float = 0.8,
    candidate_reading: str = "ちょうかい",
    candidate_pos: tuple[str, ...] = _GENERAL_NOUN_POS,
    require_original_score: bool = True,
) -> BertHomophoneResolver:
    analyzer = FakeAnalyzer(
        tokens={
            "2021年第2回日本語能力試験 懲戒N2": (
                ("懲戒", "ちょうかい", _NOUN_POS),
            ),
        },
        single_tokens={
            "聴解": (candidate_reading, candidate_pos),
            "試験": ("しけん", _GENERAL_NOUN_POS),
        },
    )
    generator = FakeCandidateGenerator(
        candidates={"懲戒": candidates},
        scores={"懲戒": original_score, "聴解": candidate_score},
    )
    return BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
        require_original_score=require_original_score,
        apply_automatically=True,
    )


def test_homophone_resolver_accepts_same_reading_candidate_with_better_context_score() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解", score=0.8),),
        original_score=0.01,
    )

    result = resolver.resolve(
        _request(_segment("2021年第2回日本語能力試験 懲戒N2"))
    )

    assert result.segments[0].text == "2021年第2回日本語能力試験 聴解N2"
    assert result.segments[0].sentences[0].words[0].text == "聴解"
    decision = result.decisions[0]
    assert decision.original_text == "懲戒"
    assert decision.selected_text == "聴解"
    assert decision.reading == "ちょうかい"
    assert decision.accepted
    assert decision.reason == "accepted_same_reading_context"
    assert decision.original_score == 0.01
    assert decision.selected_score == 0.8


def test_review_only_keeps_original_text_and_words_but_records_candidate() -> None:
    resolver = _resolver((HomophoneLanguageModelCandidate(text="聴解", score=0.8),), original_score=0.01)
    resolver.apply_automatically = False
    source = _segment("2021年第2回日本語能力試験 懲戒N2")
    result = resolver.resolve(_request(source))
    assert result.segments == (source,)
    assert result.decisions[0].accepted
    assert result.decisions[0].selected_text == "聴解"


def test_homophone_resolver_propagates_strict_confirmation_within_document() -> None:
    texts = (
        "2021年第2回日本語能力試験 懲戒N2",
        "これからN2の懲戒試験を始めます",
        "これで懲戒試験を終わります",
    )
    analyzer = FakeAnalyzer(
        tokens={text: (("懲戒", "ちょうかい", _NOUN_POS),) for text in texts},
        single_tokens={"聴解": ("ちょうかい", _GENERAL_NOUN_POS)},
    )
    generator = FakeCandidateGenerator(
        candidates={
            "懲戒": (HomophoneLanguageModelCandidate("聴解", 0.8),),
        },
        scores={"懲戒": 0.001, "聴解": 0.8},
    )
    segments = tuple(
        Segment(
            position=index,
            text=text,
            time_range=TimeRange(index, index + 1),
            sentences=(
                Sentence(
                    text=text,
                    time_range=TimeRange(index, index + 1),
                    words=(
                        Word(
                            "懲戒",
                            TimeRange(index + 0.2, index + 0.8),
                            0.7 if index == 0 else 0.99,
                        ),
                    ),
                ),
            ),
        )
        for index, text in enumerate(texts)
    )

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
        apply_automatically=True,
    ).resolve(
        HomophoneResolutionRequest(
            source_path=Path("lesson.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=segments,
        )
    )

    assert tuple("懲戒" not in segment.text for segment in result.segments) == (
        True,
        True,
        True,
    )
    assert [decision.reason for decision in result.decisions] == [
        "accepted_same_reading_context",
        "accepted_high_asr_confidence_with_strong_context",
        "accepted_high_asr_confidence_with_strong_context",
    ]
    # Every decision that changed the text, including propagated ones, is
    # recorded as applied.
    assert all(decision.applied for decision in result.decisions)


def test_document_confirmation_rejects_conflicting_mappings() -> None:
    def accepted(selected_text: str) -> HomophoneResolutionDecision:
        return HomophoneResolutionDecision(
            segment_position=0,
            sentence_index=0,
            original_text="回答",
            selected_text=selected_text,
            reading="かいとう",
            accepted=True,
            reason="accepted_same_reading_context",
            original_score=0.001,
            selected_score=0.8,
            candidates=(HomophoneCandidateScore(selected_text, "かいとう", 0.8),),
            target_start=0,
            target_end=2,
        )

    confirmed = _unambiguous_confirmed_replacements(
        (accepted("解答"), accepted("解糖"))
    )

    assert "回答" not in confirmed


def test_document_confirmation_requires_a_strong_seed_ratio() -> None:
    weak = HomophoneResolutionDecision(
        segment_position=0,
        sentence_index=0,
        original_text="回答",
        selected_text="解答",
        reading="かいとう",
        accepted=True,
        reason="accepted_same_reading_context",
        original_score=0.01,
        selected_score=0.5,
        candidates=(HomophoneCandidateScore("解答", "かいとう", 0.5),),
        target_start=0,
        target_end=2,
        score_ratio=50.0,
    )

    confirmed = _unambiguous_confirmed_replacements(
        (weak,),
        min_score_ratio=200.0,
    )

    assert confirmed == {}


def test_homophone_resolver_never_rewrites_person_name_without_external_evidence() -> None:
    text = "小野さんと話します"
    analyzer = FakeAnalyzer(
        tokens={text: (("小野", "おの", _PERSON_NAME_POS),)},
        single_tokens={"尾野": ("おの", _PERSON_NAME_POS)},
    )
    generator = FakeCandidateGenerator(
        candidates={
            "小野": (HomophoneLanguageModelCandidate("尾野", 0.9),),
        },
        scores={"小野": 0.000001, "尾野": 0.9},
    )
    word = Word("小野", TimeRange(0.0, 0.5), confidence=0.5)
    segment = Segment(
        position=0,
        text=text,
        time_range=TimeRange(0.0, 1.0),
        sentences=(Sentence(text, TimeRange(0.0, 1.0), words=(word,)),),
    )

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
        apply_automatically=True,
    ).resolve(_request(segment))

    assert result.segments[0].text == text
    assert not result.decisions[0].accepted
    assert result.decisions[0].reason == "person_name_requires_external_evidence"


def test_person_name_pos_does_not_block_a_place_name_component() -> None:
    text = "終点は川口湖です"
    analyzer = FakeAnalyzer(
        tokens={text: (("川口", "かわぐち", _PERSON_NAME_POS),)},
        single_tokens={"河口": ("かわぐち", _PERSON_NAME_POS)},
    )
    generator = FakeCandidateGenerator(
        candidates={
            "川口": (HomophoneLanguageModelCandidate("河口", 0.9),),
        },
        scores={"川口": 0.000001, "河口": 0.9},
    )
    word = Word("川口", TimeRange(0.0, 0.5), confidence=0.5)
    segment = Segment(
        position=0,
        text=text,
        time_range=TimeRange(0.0, 1.0),
        sentences=(Sentence(text, TimeRange(0.0, 1.0), words=(word,)),),
    )

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
        apply_automatically=True,
    ).resolve(_request(segment))

    assert result.segments[0].text == "終点は河口湖です"
    assert result.decisions[0].accepted


def test_document_confirmation_propagates_when_only_ratio_gate_failed() -> None:
    resolver = _resolver(())
    decision = HomophoneResolutionDecision(
        segment_position=356,
        sentence_index=0,
        original_text="懲戒",
        selected_text="懲戒",
        reading="ちょうかい",
        accepted=False,
        reason="candidate_score_ratio_too_low",
        original_score=0.000274,
        selected_score=0.000644,
        candidates=(HomophoneCandidateScore("聴解", "ちょうかい", 0.000644),),
        target_start=3,
        target_end=5,
    )

    propagated = resolver._propagate_decision(decision, {"懲戒": "聴解"})

    assert propagated.accepted
    assert propagated.selected_text == "聴解"
    assert propagated.reason == "accepted_document_consistency"


def test_document_confirmation_keeps_candidate_below_original() -> None:
    resolver = _resolver(())
    decision = HomophoneResolutionDecision(
        segment_position=356,
        sentence_index=0,
        original_text="懲戒",
        selected_text="懲戒",
        reading="ちょうかい",
        accepted=False,
        reason="candidate_score_ratio_too_low",
        original_score=0.0007,
        selected_score=0.0006,
        candidates=(HomophoneCandidateScore("聴解", "ちょうかい", 0.0006),),
        target_start=3,
        target_end=5,
    )

    propagated = resolver._propagate_decision(decision, {"懲戒": "聴解"})

    assert not propagated.accepted
    assert propagated.selected_text == "懲戒"


def test_document_conflict_vetoes_replacement_when_another_context_favors_original() -> None:
    accepted = HomophoneResolutionDecision(
        segment_position=236,
        sentence_index=0,
        original_text="会場",
        selected_text="回状",
        reading="かいじょう",
        accepted=True,
        reason="accepted_same_reading_context",
        original_score=0.00001249,
        selected_score=0.00206558,
        candidates=(HomophoneCandidateScore("回状", "かいじょう", 0.00206558),),
    )
    original_supported = HomophoneResolutionDecision(
        segment_position=235,
        sentence_index=0,
        original_text="会場",
        selected_text="会場",
        reading="かいじょう",
        accepted=False,
        reason="candidate_score_too_low",
        original_score=0.260271,
        selected_score=0.00002041,
        candidates=(HomophoneCandidateScore("回状", "かいじょう", 0.00002041),),
    )
    repeated_acceptance = HomophoneResolutionDecision(
        segment_position=239,
        sentence_index=0,
        original_text="会場",
        selected_text="回状",
        reading="かいじょう",
        accepted=True,
        reason="accepted_same_reading_context",
        original_score=0.00000415,
        selected_score=0.00266697,
        candidates=(HomophoneCandidateScore("回状", "かいじょう", 0.00266697),),
    )

    result = _reject_document_conflicts(
        (accepted, repeated_acceptance, original_supported),
        min_candidate_score=0.0001,
        score_margin=0.0,
    )

    assert not result[0].accepted
    assert result[0].selected_text == "会場"
    assert result[0].reason == "conflicting_document_context_evidence"
    assert not result[1].accepted
    assert result[1].selected_text == "会場"
    assert result[2] == original_supported


def test_document_conflict_does_not_treat_candidate_supported_rejection_as_counterevidence() -> None:
    accepted = HomophoneResolutionDecision(
        segment_position=0,
        sentence_index=0,
        original_text="懲戒",
        selected_text="聴解",
        reading="ちょうかい",
        accepted=True,
        reason="accepted_same_reading_context",
        original_score=0.001,
        selected_score=0.8,
        candidates=(HomophoneCandidateScore("聴解", "ちょうかい", 0.8),),
    )
    high_confidence_rejection = HomophoneResolutionDecision(
        segment_position=1,
        sentence_index=0,
        original_text="懲戒",
        selected_text="懲戒",
        reading="ちょうかい",
        accepted=False,
        reason="high_asr_confidence_requires_stronger_context",
        original_score=0.001,
        selected_score=0.8,
        candidates=(HomophoneCandidateScore("聴解", "ちょうかい", 0.8),),
    )

    result = _reject_document_conflicts(
        (accepted, high_confidence_rejection),
        min_candidate_score=0.0001,
        score_margin=0.0,
    )

    assert result[0] == accepted
    assert result[1] == high_confidence_rejection


def test_document_conflict_does_not_veto_a_single_contextual_acceptance() -> None:
    accepted = HomophoneResolutionDecision(
        segment_position=0,
        sentence_index=0,
        original_text="呼ん",
        selected_text="読ん",
        reading="よん",
        accepted=True,
        reason="accepted_same_reading_context",
        original_score=0.001,
        selected_score=0.2,
        candidates=(HomophoneCandidateScore("読ん", "よん", 0.2),),
    )
    original_supported = HomophoneResolutionDecision(
        segment_position=1,
        sentence_index=0,
        original_text="呼ん",
        selected_text="呼ん",
        reading="よん",
        accepted=False,
        reason="candidate_score_too_low",
        original_score=0.2,
        selected_score=0.001,
        candidates=(HomophoneCandidateScore("読ん", "よん", 0.001),),
    )

    result = _reject_document_conflicts(
        (accepted, original_supported),
        min_candidate_score=0.0001,
        score_margin=0.0,
    )

    assert result[0] == accepted


def test_homophone_resolver_preserves_original_when_same_mapping_conflicts_across_document() -> None:
    strong_candidate_text = "第2会場では体操を紹介します"
    strong_original_text = "館内には4つの会場がございます"

    class ContextualCandidateGenerator:
        def candidates_for(self, sentence_text: str, target: HomophoneTarget):
            return (HomophoneLanguageModelCandidate("回状", 0.2),)

        def score_for(
            self,
            sentence_text: str,
            target: HomophoneTarget,
            replacement_text: str,
        ) -> float:
            if sentence_text == strong_candidate_text:
                return 0.001 if replacement_text == "会場" else 0.2
            return 0.26 if replacement_text == "会場" else 0.00002

    analyzer = FakeAnalyzer(
        tokens={
            strong_candidate_text: (("会場", "かいじょう", _GENERAL_NOUN_POS),),
            strong_original_text: (("会場", "かいじょう", _GENERAL_NOUN_POS),),
        },
        single_tokens={
            "会場": ("かいじょう", _GENERAL_NOUN_POS),
            "回状": ("かいじょう", _GENERAL_NOUN_POS),
        },
    )

    def make_segment(position: int, text: str) -> Segment:
        word = Word("会場", TimeRange(position + 0.2, position + 0.6), 0.7)
        sentence = Sentence(text, TimeRange(position, position + 1), (word,))
        return Segment(position, text, sentence.time_range, (sentence,))

    segments = (
        make_segment(0, strong_candidate_text),
        make_segment(1, strong_candidate_text),
        make_segment(2, strong_original_text),
    )
    request = HomophoneResolutionRequest(
        source_path=Path("lesson.mp3"),
        working_directory=Path("work"),
        run_id="run-001",
        segments=segments,
    )

    result = BertHomophoneResolver(
        candidate_generator=ContextualCandidateGenerator(),
        analyzer=analyzer,
    ).resolve(request)

    assert tuple(segment.text for segment in result.segments) == tuple(
        segment.text for segment in segments
    )
    assert result.decisions[0].reason == "conflicting_document_context_evidence"
    assert result.decisions[1].reason == "conflicting_document_context_evidence"
    assert not result.decisions[0].accepted
    assert not result.decisions[1].accepted


def test_homophone_resolver_rejects_different_reading_candidate() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="試験", score=0.9),),
        original_score=0.1,
    )

    result = resolver.resolve(
        _request(_segment("2021年第2回日本語能力試験 懲戒N2"))
    )

    assert result.segments[0].text == "2021年第2回日本語能力試験 懲戒N2"
    decision = result.decisions[0]
    assert not decision.accepted
    assert decision.reason == "no_same_reading_candidate"
    assert decision.candidates == ()


def test_homophone_resolver_rejects_candidate_that_is_not_better_than_original() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解", score=0.2),),
        original_score=0.4,
        candidate_score=0.2,
    )

    result = resolver.resolve(
        _request(_segment("2021年第2回日本語能力試験 懲戒N2"))
    )

    assert result.segments[0].text == "2021年第2回日本語能力試験 懲戒N2"
    decision = result.decisions[0]
    assert not decision.accepted
    assert decision.reason == "candidate_not_better_than_original"
    assert decision.candidates[0].text == "聴解"


def test_homophone_resolver_requires_stronger_context_for_high_confidence_asr_word() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解", score=0.3),),
        original_score=0.01,
    )
    segment = _segment("2021年第2回日本語能力試験 懲戒N2")
    sentence = segment.sentences[0]
    confident_word = Word(
        text="懲戒",
        time_range=sentence.words[0].time_range,
        confidence=0.99,
    )
    segment = Segment(
        position=segment.position,
        text=segment.text,
        time_range=segment.time_range,
        sentences=(
            Sentence(
                text=sentence.text,
                time_range=sentence.time_range,
                words=(confident_word,),
            ),
        ),
    )

    result = resolver.resolve(_request(segment))

    assert result.segments[0].text.endswith("懲戒N2")
    decision = result.decisions[0]
    assert decision.reason == "high_asr_confidence_requires_stronger_context"
    assert decision.asr_confidence == 0.99
    assert decision.score_ratio == pytest.approx(30.0)


def test_homophone_resolver_accepts_decisive_context_despite_high_asr_confidence() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解", score=0.8),),
        original_score=0.001,
    )
    segment = _segment("2021年第2回日本語能力試験 懲戒N2")
    sentence = segment.sentences[0]
    segment = Segment(
        position=segment.position,
        text=segment.text,
        time_range=segment.time_range,
        sentences=(
            Sentence(
                text=sentence.text,
                time_range=sentence.time_range,
                words=(
                    Word(
                        "懲戒",
                        sentence.words[0].time_range,
                        confidence=0.99,
                    ),
                ),
            ),
        ),
    )

    result = resolver.resolve(_request(segment))

    assert result.segments[0].text.endswith("聴解N2")
    decision = result.decisions[0]
    assert decision.accepted
    assert decision.reason == "accepted_high_asr_confidence_with_strong_context"
    assert decision.score_ratio == pytest.approx(800.0)


def test_homophone_resolver_rejects_weak_contextual_ratio() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解", score=0.15),),
        original_score=0.01,
    )

    result = resolver.resolve(
        _request(_segment("2021年第2回日本語能力試験 懲戒N2"))
    )

    assert result.segments[0].text.endswith("懲戒N2")
    assert result.decisions[0].reason == "candidate_score_ratio_too_low"


def test_homophone_resolver_always_enforces_minimum_candidate_score() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解", score=0.00001),),
        original_score=0.00000001,
    )

    result = resolver.resolve(
        _request(_segment("2021年第2回日本語能力試験 懲戒N2"))
    )

    assert result.segments[0].text.endswith("懲戒N2")
    assert result.decisions[0].reason == "candidate_score_too_low"


def test_homophone_resolver_rejects_candidate_that_is_not_a_single_token() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解N2", score=0.9),),
        original_score=0.1,
    )

    result = resolver.resolve(
        _request(_segment("2021年第2回日本語能力試験 懲戒N2"))
    )

    assert result.segments[0].text == "2021年第2回日本語能力試験 懲戒N2"
    assert result.decisions[0].reason == "no_same_reading_candidate"


def test_homophone_resolver_can_accept_when_original_score_is_unavailable_if_configured() -> None:
    resolver = _resolver(
        (HomophoneLanguageModelCandidate(text="聴解", score=0.8),),
        original_score=None,
        require_original_score=False,
    )

    result = resolver.resolve(
        _request(_segment("2021年第2回日本語能力試験 懲戒N2"))
    )

    assert result.segments[0].text == "2021年第2回日本語能力試験 聴解N2"
    assert result.decisions[0].reason == "accepted_same_reading_context"


def test_homophone_resolver_rejects_kana_only_replacement_for_kanji_word() -> None:
    analyzer = FakeAnalyzer(
        tokens={
            "手を挙げてください": (
                ("挙げ", "あげ", ("動詞", "一般", "*", "*", "*", "*")),
            ),
        },
        single_tokens={
            "あげ": ("あげ", ("動詞", "一般", "*", "*", "*", "*")),
        },
    )
    generator = FakeCandidateGenerator(
        candidates={
            "挙げ": (HomophoneLanguageModelCandidate(text="あげ", score=0.8),),
        },
        scores={"挙げ": 0.1, "あげ": 0.8},
    )
    resolver = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    )
    word = Word(
        text="挙げ",
        time_range=TimeRange(0.2, 0.5),
        confidence=0.8,
    )
    sentence = Sentence(
        text="手を挙げてください",
        time_range=TimeRange(0.0, 1.0),
        words=(word,),
    )
    segment = Segment(
        position=0,
        text=sentence.text,
        time_range=sentence.time_range,
        sentences=(sentence,),
    )

    result = resolver.resolve(_request(segment))

    assert result.segments[0].text == "手を挙げてください"
    assert result.decisions[0].reason == "no_same_reading_candidate"


def test_homophone_resolver_rejects_kanji_replacement_for_kana_word() -> None:
    analyzer = FakeAnalyzer(
        tokens={
            "なかなか進まない": (
                ("なかなか", "なかなか", ("副詞", "*", "*", "*", "*", "*")),
            ),
        },
        single_tokens={
            "中中": ("なかなか", ("副詞", "*", "*", "*", "*", "*")),
        },
    )
    generator = FakeCandidateGenerator(
        candidates={
            "なかなか": (HomophoneLanguageModelCandidate(text="中中", score=0.8),),
        },
        scores={"なかなか": 0.001, "中中": 0.8},
    )
    word = Word("なかなか", TimeRange(0.0, 0.5), 0.2)
    sentence = Sentence("なかなか進まない", TimeRange(0.0, 1.0), (word,))
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    assert result.segments[0].text == "なかなか進まない"
    assert result.decisions[0].reason == "no_same_reading_candidate"


def test_homophone_resolver_scores_at_most_three_suspicious_targets_per_sentence(
) -> None:
    surfaces = ("甲乙", "丙丁", "戊己", "庚辛")
    candidates = ("甲乙候", "丙丁候", "戊己候", "庚辛候")
    readings = ("こうおつ", "へいてい", "ぼき", "こうしん")
    analyzer = FakeAnalyzer(
        tokens={
            "".join(surfaces): tuple(
                (surface, reading, _GENERAL_NOUN_POS)
                for surface, reading in zip(surfaces, readings, strict=True)
            )
        },
        single_tokens={
            candidate: (reading, _GENERAL_NOUN_POS)
            for candidate, reading in zip(candidates, readings, strict=True)
        },
    )
    generator = PrefilterCandidateGenerator(
        candidates={
            surface: (HomophoneLanguageModelCandidate(candidate, 0.8),)
            for surface, candidate in zip(surfaces, candidates, strict=True)
        },
        scores={candidate: 0.8 for candidate in candidates},
        original_scores=dict(zip(surfaces, (0.9, 0.1, 0.2, 0.3), strict=True)),
        vocabulary_ranks=dict(zip(surfaces, (0.1, 0.2, 0.3, 0.4), strict=True)),
    )
    words = tuple(
        Word(
            text=surface,
            time_range=TimeRange(index, index + 0.5),
            confidence=0.9,
        )
        for index, surface in enumerate(surfaces)
    )
    sentence = Sentence(
        text="".join(surfaces),
        time_range=TimeRange(0.0, 4.0),
        words=words,
    )
    segment = Segment(
        position=0,
        text=sentence.text,
        time_range=sentence.time_range,
        sentences=(sentence,),
    )

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
        max_targets_per_sentence=3,
    ).resolve(_request(segment))

    assert tuple(target.text for target in generator.seen_targets) == surfaces[1:]
    assert len(result.decisions) == 3
    assert any(
        audit.surface == "甲乙" and audit.reason == "prefilter_target_limit"
        for audit in result.candidate_generation_audits
    )


def test_homophone_resolver_audits_short_and_cross_morpheme_targets() -> None:
    analyzer = FakeAnalyzer(
        tokens={
            "年賞": (
                ("年", "ねん", _GENERAL_NOUN_POS),
                ("賞", "しょう", _GENERAL_NOUN_POS),
            )
        },
        single_tokens={},
    )
    generator = PrefilterCandidateGenerator(candidates={}, scores={})

    words = (
        Word("年", TimeRange(0.0, 0.2), 0.98),
        Word("賞", TimeRange(0.2, 0.4), 0.98),
    )
    sentence = Sentence("年賞", TimeRange(0.0, 0.5), words)
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    reasons = {
        (audit.surface, audit.reason)
        for audit in result.candidate_generation_audits
    }
    assert ("年", "single_character_filtered") in reasons
    assert ("賞", "single_character_filtered") in reasons
    assert ("年賞", "cross_morpheme_target_not_generated") in reasons
    assert result.segments[0].text == "年賞"
    assert result.decisions == ()


def test_homophone_resolver_audits_high_confidence_general_single_noun() -> None:
    analyzer = FakeAnalyzer(
        tokens={"得": (("得", "とく", _GENERAL_NOUN_POS),)},
        single_tokens={
            "徳": ("とく", _GENERAL_NOUN_POS),
            "解く": ("とく", ("動詞", "一般", "*", "*", "五段-カ行", "終止形-一般")),
            "とく": ("とく", _GENERAL_NOUN_POS),
        },
    )
    generator = PrefilterCandidateGenerator(candidates={}, scores={})
    word = Word("得", TimeRange(0.0, 0.5), 0.98)
    sentence = Sentence("得", TimeRange(0.0, 0.5), (word,))
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    assert tuple(
        (audit.surface, audit.reason)
        for audit in result.candidate_generation_audits
    ) == (("得", "single_character_filtered"),)


def test_homophone_resolver_audits_high_confidence_proper_noun_without_candidates(
) -> None:
    proper_place_pos = ("名詞", "固有名詞", "地名", "国", "*", "*")
    analyzer = FakeAnalyzer(
        tokens={"中国": (("中国", "ちゅうごく", proper_place_pos),)},
        single_tokens={"年商": ("ねんしょう", _GENERAL_NOUN_POS)},
    )
    generator = PrefilterCandidateGenerator(candidates={}, scores={})
    word = Word("中国", TimeRange(0.0, 0.5), 0.98)
    sentence = Sentence("中国", TimeRange(0.0, 0.5), (word,))
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    assert tuple(
        (audit.surface, audit.reason)
        for audit in result.candidate_generation_audits
    ) == (("中国", "no_same_reading_lexical_candidate"),)


def test_homophone_resolver_audits_missing_inflected_candidate() -> None:
    verb_pos = ("動詞", "一般", "*", "*", "下一段-マ行", "連用形-一般")
    analyzer = FakeAnalyzer(
        tokens={"詰め": (("詰め", "つめ", verb_pos),)},
        single_tokens={
            "摘め": ("つめ", verb_pos),
            "積め": ("つめ", verb_pos),
        },
    )
    generator = PrefilterCandidateGenerator(candidates={}, scores={})

    word = Word("詰め", TimeRange(0.0, 0.5), 0.98)
    sentence = Sentence("詰め", TimeRange(0.0, 0.5), (word,))
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    assert tuple(
        (audit.surface, audit.reason)
        for audit in result.candidate_generation_audits
    ) == (("詰め", "inflected_candidate_not_generated"),)
    assert result.segments[0].text == "詰め"


def test_homophone_resolver_audits_different_reading_candidates() -> None:
    analyzer = FakeAnalyzer(
        tokens={"中国": (("中国", "ちゅうごく", _GENERAL_NOUN_POS),)},
        single_tokens={"中学": ("ちゅうがく", _GENERAL_NOUN_POS)},
    )
    generator = PrefilterCandidateGenerator(
        candidates={
            "中国": (HomophoneLanguageModelCandidate("中学", 0.8),),
        },
        scores={"中学": 0.8},
        original_scores={"中国": 0.1},
    )

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(_segment("中国")))

    audit = result.candidate_generation_audits[0]
    assert audit.reason == "different_reading_candidate_filtered"
    assert audit.candidate_count == 1
    assert audit.candidate_examples == ("中学",)
    assert result.segments[0].text == "中国"
    assert result.decisions[0].reason == "no_same_reading_candidate"


def test_homophone_resolver_prioritizes_missing_inflection_audit() -> None:
    verb_pos = ("動詞", "一般", "*", "*", "下一段-マ行", "連用形-一般")
    analyzer = FakeAnalyzer(
        tokens={"詰め": (("詰め", "つめ", verb_pos),)},
        single_tokens={"あり": ("あり", verb_pos)},
    )
    generator = PrefilterCandidateGenerator(
        candidates={
            "詰め": (HomophoneLanguageModelCandidate("あり", 0.8),),
        },
        scores={"あり": 0.8},
        original_scores={"詰め": 0.1},
    )
    word = Word("詰め", TimeRange(0.0, 0.5), 0.98)
    sentence = Sentence("詰め", TimeRange(0.0, 0.5), (word,))
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    audit = result.candidate_generation_audits[0]
    assert audit.reason == "inflected_candidate_not_generated"
    assert audit.candidate_examples == ("あり",)
    assert result.decisions[0].reason == "no_same_reading_candidate"


def test_homophone_resolver_does_not_audit_high_confidence_normal_target() -> None:
    analyzer = FakeAnalyzer(
        tokens={"中国": (("中国", "ちゅうごく", _GENERAL_NOUN_POS),)},
        single_tokens={"中学": ("ちゅうがく", _GENERAL_NOUN_POS)},
    )
    generator = PrefilterCandidateGenerator(
        candidates={
            "中国": (HomophoneLanguageModelCandidate("中学", 0.8),),
        },
        scores={"中学": 0.8},
        original_scores={"中国": 0.1},
    )
    word = Word("中国", TimeRange(0.0, 0.5), 0.95)
    sentence = Sentence("中国", TimeRange(0.0, 1.0), (word,))
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    assert result.candidate_generation_audits == ()
    assert result.segments[0].text == "中国"
    assert result.decisions[0].reason == "no_same_reading_candidate"


def test_homophone_resolver_generates_single_character_shadow_without_replacement(
) -> None:
    analyzer = FakeAnalyzer(
        tokens={"得": (("得", "とく", _GENERAL_NOUN_POS),)},
        single_tokens={
            "徳": ("とく", _GENERAL_NOUN_POS),
            "解く": (
                "とく",
                ("動詞", "一般", "*", "*", "五段-カ行", "終止形-一般"),
            ),
            "とく": ("とく", _GENERAL_NOUN_POS),
        },
    )
    generator = PrefilterCandidateGenerator(
        candidates={
            "得": (
                HomophoneLanguageModelCandidate("徳", 0.8),
                HomophoneLanguageModelCandidate("解く", 0.2),
                HomophoneLanguageModelCandidate("とく", 0.1),
            ),
        },
        scores={"得": 0.01, "徳": 0.8, "解く": 0.2, "とく": 0.1},
    )
    segment = _segment("得")

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    shadow = result.shadow_candidates[0]
    assert shadow.generated_candidates == ("徳", "解く", "とく")
    assert shadow.filtered_out_candidates == ("解く", "とく")
    assert (shadow.strategy, shadow.surface, shadow.candidates) == (
        "single_character",
        "得",
        ("徳",),
    )
    assert shadow.original_score == 0.01
    assert tuple(
        (candidate.text, candidate.score)
        for candidate in shadow.candidate_scores
    ) == (("徳", 0.8),)
    assert tuple(
        (candidate.text, candidate.rank, candidate.score)
        for candidate in shadow.ranked_candidates
    ) == (("徳", 1, 0.8),)
    assert shadow.top_candidate == "徳"
    assert shadow.top_score_margin is None
    assert shadow.top_score_ratio_vs_original == 80.0
    assert len(generator.shadow_score_batches) == 1
    assert result.segments == (segment,)
    assert result.decisions == ()


def test_homophone_resolver_generates_cross_morpheme_shadow_without_replacement(
) -> None:
    analyzer = FakeAnalyzer(
        tokens={
            "年賞": (
                ("年", "ねん", _GENERAL_NOUN_POS),
                ("賞", "しょう", _GENERAL_NOUN_POS),
            )
        },
        single_tokens={"年商": ("ねんしょう", _GENERAL_NOUN_POS)},
    )
    generator = PrefilterCandidateGenerator(
        candidates={
            "年賞": (HomophoneLanguageModelCandidate("年商", 0.8),),
        },
        scores={},
    )
    segment = _segment("年賞")

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    shadow = next(
        item for item in result.shadow_candidates if item.strategy == "cross_morpheme"
    )
    assert (shadow.surface, shadow.candidates, shadow.morpheme_span) == (
        "年賞",
        ("年商",),
        ("年", "賞"),
    )
    assert result.segments == (segment,)
    assert result.decisions == ()


def test_homophone_resolver_generates_inflected_shadow_without_replacement() -> None:
    verb_pos = ("動詞", "一般", "*", "*", "下一段-マ行", "連用形-一般")
    analyzer = FakeAnalyzer(
        tokens={"詰め": (("詰め", "つめ", verb_pos),)},
        single_tokens={
            "摘め": ("つめ", verb_pos),
            "積め": ("つめ", verb_pos),
        },
    )
    generator = PrefilterCandidateGenerator(
        candidates={},
        scores={"詰め": 0.01, "摘め": 0.1, "積め": 0.5},
        inflected_candidates={"詰め": ("摘め", "積め")},
    )
    segment = _segment("詰め")

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
    ).resolve(_request(segment))

    shadow = result.shadow_candidates[0]
    assert (shadow.strategy, shadow.surface, shadow.candidates) == (
        "inflected",
        "詰め",
        ("摘め", "積め"),
    )
    assert tuple(
        (candidate.text, candidate.rank)
        for candidate in shadow.ranked_candidates
    ) == (("積め", 1), ("摘め", 2))
    assert shadow.top_candidate == "積め"
    assert shadow.top_score_margin == 0.4
    assert shadow.top_score_ratio_vs_original == 50.0
    assert shadow.relative_acceptance_status == "not_evaluated"
    assert shadow.relative_acceptance_reason == "context_probe_audit_disabled"
    assert shadow.score_method == "cheap_prerank_only"
    assert shadow.accepted_candidate is None
    assert shadow.context_verifications == ()
    assert generator.context_probe_batches == []
    assert result.segments == (segment,)
    assert result.decisions == ()


def test_context_probe_audit_is_opt_in_and_never_accepts_shadow_candidate() -> None:
    verb_pos = ("動詞", "一般", "*", "*", "下一段-マ行", "連用形-一般")
    analyzer = FakeAnalyzer(
        tokens={"詰め": (("詰め", "つめ", verb_pos),)},
        single_tokens={
            "摘め": ("つめ", verb_pos),
            "積め": ("つめ", verb_pos),
        },
    )
    generator = PrefilterCandidateGenerator(
        candidates={},
        scores={"詰め": 0.01, "摘め": 0.1, "積め": 0.5},
        inflected_candidates={"詰め": ("摘め", "積め")},
    )
    segment = _segment("詰め")

    result = BertHomophoneResolver(
        candidate_generator=generator,
        analyzer=analyzer,
        enable_context_probe_audit=True,
    ).resolve(_request(segment))

    shadow = result.shadow_candidates[0]
    assert shadow.relative_acceptance_status == "audit_only"
    assert shadow.relative_acceptance_reason == "context_probes_are_non_decisive"
    assert shadow.score_method == "cheap_prerank_with_context_probe_audit"
    assert shadow.accepted_candidate is None
    assert shadow.context_verifications
    assert len(generator.context_probe_batches) == 1
    assert result.segments == (segment,)
    assert result.decisions == ()


def test_inflected_surface_is_derived_from_matching_lemma_stems() -> None:
    assert _inflected_surface_from_lemma("書い", "書く", "描く") == "描い"
    assert _inflected_surface_from_lemma("詰め", "詰める", "積める") == "積め"
    assert _inflected_surface_from_lemma("お書き", "書く", "描く") is None


def test_asr_reading_variant_allows_one_normalized_sound_difference() -> None:
    assert _plausible_asr_reading_variant("かく", "えがく")
    assert _plausible_asr_reading_variant("かい", "えがい")
    assert not _plausible_asr_reading_variant("かく", "しらべる")


def test_context_probe_audit_records_majority_on_both_sides() -> None:
    bilateral = _context_probe_verification(
        "候補",
        ((0.1, 0.1, 0.1), (0.1, 0.1, 0.1)),
        ((0.2, 0.2, 0.05), (0.2, 0.2, 0.05)),
    )
    unilateral = _context_probe_verification(
        "候補",
        ((0.1, 0.1, 0.1), (0.1, 0.1, 0.1)),
        ((0.2, 0.2, 0.05), (0.2, 0.05, 0.05)),
    )

    assert bilateral.bilateral_majority
    assert (bilateral.left_wins, bilateral.right_wins) == (2, 2)
    assert not unilateral.bilateral_majority
    assert unilateral.reason == "right_probe_majority_missing"


def test_inflected_lexical_candidates_include_near_reading_lemma_in_shadow() -> None:
    analyzer = SudachiReadingAnalyzer()
    target_morpheme = analyzer.analyze_single_token("書い")
    candidate_lemma = analyzer.analyze_single_token("描く")
    assert target_morpheme is not None
    assert candidate_lemma is not None

    generator = BertMaskedLanguageHomophoneCandidateGenerator(analyzer=analyzer)
    generator._tokenizer = object()
    generator._model = object()
    generator._torch = object()
    generator._vocabulary_pieces = (
        _VocabularyPiece(
            surface=candidate_lemma.surface,
            reading=candidate_lemma.reading,
            part_of_speech=candidate_lemma.part_of_speech,
            dictionary_form=candidate_lemma.dictionary_form,
        ),
    )
    target = HomophoneTarget(
        text=target_morpheme.surface,
        reading=target_morpheme.reading,
        part_of_speech=target_morpheme.part_of_speech,
        start=0,
        end=len(target_morpheme.surface),
    )

    assert generator.inflected_lexical_candidates_for(target) == ("描い",)


def test_dependency_rejection_preserves_original_and_marks_review():
    from jp_learning_platform.infrastructure.dependency_homophone_verifier import DependencyVerification
    class Verifier:
        def verify(self,*args):return DependencyVerification(False,'dependency_context_inconclusive',('nsubj:test',),1.02)
    resolver=_resolver((HomophoneLanguageModelCandidate(text='聴解',score=.8),),original_score=.01)
    resolver.syntax_verifier=Verifier()
    resolver.dependency_audit_only=False
    original=_segment('2021年第2回日本語能力試験 懲戒N2')
    result=resolver.resolve(_request(original))
    assert result.segments[0].text==original.text
    assert result.decisions[0].review_required
    assert result.decisions[0].dependency_context_ratio==1.02
    assert 'homophone_review_required' in result.segments[0].sentences[0].anomaly_kinds
    assert resolver._propagate_decision(result.decisions[0],{'懲戒':'聴解'})==result.decisions[0]


def test_close_candidates_cannot_force_replacement():
    class Verifier:
        def verify(self,*args):raise AssertionError('ambiguous ranking must stop first')
    resolver=_resolver((HomophoneLanguageModelCandidate(text='聴解',score=.8),
                        HomophoneLanguageModelCandidate(text='懲戒',score=.79)),original_score=.01)
    # A distinct alternative with the same reading is necessary for ambiguity.
    resolver.analyzer.single_tokens['町会']=('ちょうかい',_NOUN_POS)
    resolver.candidate_generator.candidates['懲戒']=(HomophoneLanguageModelCandidate('聴解',.8),HomophoneLanguageModelCandidate('町会',.79))
    resolver.syntax_verifier=Verifier()
    resolver.dependency_audit_only=False
    result=resolver.resolve(_request(_segment('2021年第2回日本語能力試験 懲戒N2')))
    assert not result.decisions[0].accepted
    assert result.decisions[0].reason=='ambiguous_context_candidates'


def test_inflected_candidates_enter_active_resolution_with_dependency_evidence():
    from jp_learning_platform.infrastructure.dependency_homophone_verifier import DependencyVerification
    class Generator(FakeCandidateGenerator):
        def lexical_candidates_for(self,target):return ()
        def original_scores_for(self,text,targets):return tuple(.01 for _ in targets)
        def inflected_lexical_candidates_for(self,target):return ('聴解',)
        def scores_for_replacements(self,requests):return tuple(tuple(.8 for _ in r.replacements) for r in requests)
    class Verifier:
        def verify(self,*args):return DependencyVerification(True,'dependency_context_supported',('obj:test',),2.)
    resolver=_resolver((),original_score=.01)
    resolver.candidate_generator=Generator(candidates={},scores={'懲戒':.01})
    resolver.syntax_verifier=Verifier()
    resolver.dependency_audit_only=False
    result=resolver.resolve(_request(_segment('2021年第2回日本語能力試験 懲戒N2')))
    assert result.decisions[0].accepted
    assert result.decisions[0].dependency_reason=='dependency_context_supported'
    assert '聴解' in result.segments[0].text


def test_dependency_audit_does_not_veto_legacy_correction_or_suppress_learning():
    from jp_learning_platform.infrastructure.dependency_homophone_verifier import DependencyVerification
    class Audit:
        def verify(self,*args):return DependencyVerification(False,'dependency_role_changed')
    resolver=_resolver((HomophoneLanguageModelCandidate('聴解',.8),),original_score=.01)
    resolver.syntax_verifier=Audit()
    assert resolver.dependency_audit_only
    result=resolver.resolve(_request(_segment('2021年第2回日本語能力試験 懲戒N2')))
    assert result.decisions[0].accepted
    assert not result.decisions[0].review_required
    assert result.decisions[0].dependency_reason=='dependency_role_changed'
    assert '聴解' in result.segments[0].text
    assert 'homophone_review_required' not in result.segments[0].sentences[0].anomaly_kinds


def test_applied_flag_is_false_in_review_only_and_true_when_replacement_is_written() -> None:
    source = _segment("2021年第2回日本語能力試験 懲戒N2")
    candidates = (HomophoneLanguageModelCandidate(text="聴解", score=0.8),)

    review = _resolver(candidates, original_score=0.01)
    review.apply_automatically = False
    review_decision = review.resolve(_request(source)).decisions[0]
    assert review_decision.accepted and not review_decision.applied

    automatic = _resolver(candidates, original_score=0.01)
    automatic_result = automatic.resolve(_request(source))
    assert automatic_result.decisions[0].accepted and automatic_result.decisions[0].applied
    assert "聴解" in automatic_result.segments[0].text


def test_review_only_keeps_dependency_review_information_out_of_the_transcript() -> None:
    from jp_learning_platform.infrastructure.dependency_homophone_verifier import DependencyVerification

    class Verifier:
        def verify(self, *args):
            return DependencyVerification(False, "dependency_context_inconclusive", ("nsubj:test",), 1.02)

    source = _segment("2021年第2回日本語能力試験 懲戒N2")
    for apply in (False, True):
        resolver = _resolver((HomophoneLanguageModelCandidate(text="聴解", score=0.8),), original_score=0.01)
        resolver.syntax_verifier = Verifier()
        resolver.dependency_audit_only = False
        resolver.apply_automatically = apply
        result = resolver.resolve(_request(source))
        # The information is always reported separately.
        assert result.review_required_sentences == ((source.position, 0),)
        marked = "homophone_review_required" in result.segments[0].sentences[0].anomaly_kinds
        if apply:
            assert marked
        else:
            assert result.segments == (source,)
            assert not marked


def test_applied_evidence_verifies_multiple_edits_and_repeated_surfaces():
    from dataclasses import replace
    from jp_learning_platform.infrastructure.homophone_resolver import _record_applied_decisions
    old = _segment('前年と前年')
    decisions = tuple(HomophoneResolutionDecision(
        segment_position=0, sentence_index=0, original_text='前年', selected_text=selected,
        reading='ぜんねん', accepted=True, reason='accepted_same_reading_context',
        target_start=start, target_end=start + 2,
    ) for start, selected in [(0, '全年分'), (3, '全年')])
    after_sentence = replace(old.sentences[0], text='全年分と全年')
    after = replace(old, text='全年分と全年', sentences=(after_sentence,))
    assert all(d.applied for d in _record_applied_decisions((old,), (after,), decisions, True))
    with pytest.raises(ValueError, match='recorded edits'):
        _record_applied_decisions((old,), (old,), decisions, True)
    with pytest.raises(ValueError, match='target range'):
        _record_applied_decisions((old,), (after,), (replace(decisions[0], target_end=99),), True)
    with pytest.raises(ValueError, match='overlapping'):
        _record_applied_decisions((old,), (after,), (decisions[0], decisions[0]), True)
