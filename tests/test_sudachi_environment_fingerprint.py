"""A Sudachi/dictionary upgrade must recompute exactly the stages it can change."""

from __future__ import annotations

import pytest

from jp_learning_platform.infrastructure import analysis_environment
from jp_learning_platform.infrastructure.faster_whisper_transcriber import FasterWhisperTranscriber
from jp_learning_platform.infrastructure.homophone_resolver import (
    SudachiReadingAnalyzer,
)
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
    JapaneseSentenceBoundaryResolver,
)
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    JapaneseLearningWordNormalizer,
    JapaneseMorpheme,
)
from jp_learning_platform.infrastructure.transcript_anomaly_detector import (
    ConservativeTranscriptAnomalyDetector,
)
from jp_learning_platform.infrastructure.word_subtitle_builder import (
    WordSubtitleBuilder,
)
from jp_learning_platform.workflow.sentence_boundary_stage import (
    SentenceBoundaryResolutionStage,
)
from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
from jp_learning_platform.workflow.subtitle_pipeline_runner import (
    _cumulative_stage_fingerprints,
)
from jp_learning_platform.workflow.transcript_anomaly_stage import (
    TranscriptAnomalyAnalysisStage,
)
from jp_learning_platform.workflow.word_normalization_stage import (
    WordNormalizationStage,
)
from jp_learning_platform.workflow.whisper_stage import WhisperStage


class _UnrelatedStage:
    """A stage that does not depend on Sudachi."""


class _Tail:
    """Stands for stages after the subtitle builder."""


class _Analyzer:
    """Analyzer like SudachiMorphologicalAnalyzer, without needing sudachipy."""

    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        return ()

    def cache_fingerprint_identity(self) -> str:
        return analysis_environment.sudachi_environment_identity()


def _install(monkeypatch: pytest.MonkeyPatch, **versions: str) -> None:
    monkeypatch.setattr(
        analysis_environment,
        "_distribution_versions",
        lambda: tuple(sorted(versions.items())),
    )
    analysis_environment.sudachi_environment_identity.cache_clear()


@pytest.fixture(autouse=True)
def _reset_identity_cache():
    yield
    analysis_environment.sudachi_environment_identity.cache_clear()


def test_identity_names_sudachi_and_dictionary_versions(monkeypatch) -> None:
    _install(monkeypatch, sudachipy="0.6.8", **{"sudachidict-core": "20240109"})
    identity = analysis_environment.sudachi_environment_identity()
    assert "sudachipy=0.6.8" in identity and "sudachidict-core=20240109" in identity
    _install(monkeypatch, sudachipy="0.6.8", **{"sudachidict-core": "20250101"})
    assert analysis_environment.sudachi_environment_identity() != identity


def test_missing_sudachi_has_stable_identity(monkeypatch) -> None:
    _install(monkeypatch)
    assert analysis_environment.sudachi_environment_identity() == "sudachi:not-installed"


def _fingerprints() -> tuple[str, ...]:
    analyzer = _Analyzer()
    stages = (
        _UnrelatedStage(),
        TranscriptAnomalyAnalysisStage(ConservativeTranscriptAnomalyDetector()),
        SentenceBoundaryResolutionStage(
            JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)
        ),
        WordNormalizationStage(JapaneseLearningWordNormalizer(analyzer)),
        SubtitleBuilderStage(WordSubtitleBuilder()),
        _Tail(),
    )
    return _cumulative_stage_fingerprints("ns", stages, audio_normalizer=None)


def test_dictionary_upgrade_recomputes_from_first_sudachi_stage(monkeypatch) -> None:
    _install(monkeypatch, sudachipy="0.6.8", **{"sudachidict-core": "20240109"})
    before = _fingerprints()
    assert before == _fingerprints()  # deterministic

    _install(monkeypatch, sudachipy="0.6.8", **{"sudachidict-core": "20250101"})
    after = _fingerprints()

    assert before[0] == after[0], "an unrelated stage must keep its cache"
    for index in range(1, len(before)):
        assert before[index] != after[index], f"stage {index} must recompute"


def test_each_hidden_consumer_changes_its_own_fingerprint(monkeypatch) -> None:
    """Consumers that build their own analyzer are covered, not only visible ones."""
    consumers = {
        "anomaly": lambda: TranscriptAnomalyAnalysisStage(
            ConservativeTranscriptAnomalyDetector()
        ),
        "builder": lambda: SubtitleBuilderStage(WordSubtitleBuilder()),
        "normalizer": lambda: WordNormalizationStage(
            JapaneseLearningWordNormalizer(_Analyzer())
        ),
        "reading": lambda: SudachiReadingAnalyzer(),
    }
    for name, make in consumers.items():
        _install(monkeypatch, **{"sudachidict-core": "1"})
        first = _cumulative_stage_fingerprints("ns", (make(),), audio_normalizer=None)
        _install(monkeypatch, **{"sudachidict-core": "2"})
        second = _cumulative_stage_fingerprints("ns", (make(),), audio_normalizer=None)
        assert first != second, name


def test_components_without_sudachi_dependency_ignore_the_upgrade(monkeypatch) -> None:
    _install(monkeypatch, **{"sudachidict-core": "1"})
    first = _cumulative_stage_fingerprints("ns", (_Tail(),), audio_normalizer=None)
    _install(monkeypatch, **{"sudachidict-core": "2"})
    assert first == _cumulative_stage_fingerprints("ns", (_Tail(),), audio_normalizer=None)


def test_real_transcriber_fingerprint_changes_when_dictionary_changes(monkeypatch) -> None:
    stage = WhisperStage(FasterWhisperTranscriber())
    _install(monkeypatch, **{"sudachidict-core": "1"})
    before = _cumulative_stage_fingerprints("ns", (stage,), audio_normalizer=None)
    _install(monkeypatch, **{"sudachidict-core": "2"})
    assert before != _cumulative_stage_fingerprints("ns", (stage,), audio_normalizer=None)


def test_ginza_identity_tracks_parser_and_model_package_versions(monkeypatch) -> None:
    versions = {"spacy": "3", "ginza": "5", "ja-ginza": "1"}
    monkeypatch.setattr(analysis_environment.metadata, "version", versions.__getitem__)
    analysis_environment.ginza_environment_identity.cache_clear()
    try:
        before = analysis_environment.ginza_environment_identity()
        versions["ja-ginza"] = "2"
        analysis_environment.ginza_environment_identity.cache_clear()
        assert before != analysis_environment.ginza_environment_identity()
    finally:
        analysis_environment.ginza_environment_identity.cache_clear()


def test_boundary_resolver_fingerprint_tracks_ginza_even_without_sudachi(monkeypatch) -> None:
    """Dependency parsing happens in module helpers, invisible to class source."""
    versions = {"spacy": "3", "ginza": "5", "ja-ginza": "1", "librosa": "0.11"}
    monkeypatch.setattr(analysis_environment.metadata, "version", versions.__getitem__)

    def fingerprint() -> str:
        analysis_environment.ginza_environment_identity.cache_clear()
        stage = SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver())
        return _cumulative_stage_fingerprints("ns", (stage,), audio_normalizer=None)[0]

    try:
        before = fingerprint()
        assert before == fingerprint()
        versions["ja-ginza"] = "2"
        after_ginza_update = fingerprint()
        assert before != after_ginza_update
        versions["librosa"] = "0.12"
        assert after_ginza_update != fingerprint()
    finally:
        analysis_environment.ginza_environment_identity.cache_clear()


def test_reference_content_invalidates_boundary_stage_cache() -> None:
    def fingerprint(reference):
        stage = SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(speaker_reference_text=reference))
        return _cumulative_stage_fingerprints("ns", (stage,), audio_normalizer=None)[0]

    reference = "女：はい。\n男：じゃあ、確認してください。"
    assert fingerprint(reference) == fingerprint(reference)
    assert fingerprint(reference) != fingerprint(reference.replace("男：", "女："))
    assert fingerprint(reference) != fingerprint(None)
