"""Stage cache fingerprints must cover business fields (even ones whose
names contain "token") while excluding private runtime state and
credential-like fields that opt out explicitly via
``field(metadata={"cache_fingerprint": False})``.

The compatibility section pins the historical V0 semantics with a frozen,
git-free replica of the old field filter (``"token" in name``) so existing
caches can be verified without a repository; a separate one-off script
validates the replica against the real HEAD source.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, fields, is_dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path

import pytest

from jp_learning_platform.domain.models import Document, PipelineContext
from jp_learning_platform.infrastructure.faster_whisper_transcriber import (
    FasterWhisperTranscriber,
)
from jp_learning_platform.infrastructure.homophone_resolver import (
    BertHomophoneResolver,
)
from jp_learning_platform.infrastructure.pipeline_cache import (
    FFmpegAudioNormalizer,
    LocalPipelineContextCache,
)
from jp_learning_platform.infrastructure.qwen_repairer import LlamaCppQwenRepairer
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
from jp_learning_platform.workflow import subtitle_pipeline_runner as runner
from jp_learning_platform.workflow.homophone_stage import HomophoneResolutionStage
from jp_learning_platform.workflow.qwen_repair_stage import QwenRepairStage
from jp_learning_platform.workflow.reviewed_transcript_stage import (
    ReviewedTranscriptStage,
)
from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
from jp_learning_platform.workflow.subtitle_pipeline_runner import (
    SubtitlePipelineRunner,
    _add_environment_identity,
    _cumulative_stage_fingerprints,
    _implementation_digest,
    _stable_configuration,
)
from jp_learning_platform.workflow.whisper_stage import WhisperStage
from jp_learning_platform.workflow.whisperx_alignment_stage import (
    WhisperXAlignmentStage,
)


class _UnrelatedStage:
    """Stands for a stage that shares no configuration with the repairer."""


class _Level(Enum):
    LOW = "low"


def _repair_stage(max_tokens: int) -> QwenRepairStage:
    return QwenRepairStage(
        LlamaCppQwenRepairer(model_path=Path("qwen.gguf"), max_tokens=max_tokens)
    )


def _homophone_stage(min_token_chars: int) -> HomophoneResolutionStage:
    return HomophoneResolutionStage(
        resolver=BertHomophoneResolver(min_token_chars=min_token_chars)
    )


def _whisper_stage() -> WhisperStage:
    return WhisperStage(FasterWhisperTranscriber())


def _alignment_stage() -> WhisperXAlignmentStage:
    return WhisperXAlignmentStage(WhisperXAlignerAdapter(device="cpu"))


def _reviewed_stage() -> ReviewedTranscriptStage:
    return ReviewedTranscriptStage(catalog_json="{}")


def _builder_stage() -> SubtitleBuilderStage:
    return SubtitleBuilderStage(WordSubtitleBuilder())


def _fingerprints(stages: tuple[object, ...]) -> tuple[str, ...]:
    return _cumulative_stage_fingerprints("ns", stages, audio_normalizer=None)


def test_max_tokens_change_recomputes_repair_stage_fingerprint() -> None:
    before = _fingerprints((_repair_stage(128),))
    after = _fingerprints((_repair_stage(256),))

    assert before != after


def test_min_token_chars_change_recomputes_homophone_stage_fingerprint() -> None:
    before = _fingerprints((_homophone_stage(2),))
    after = _fingerprints((_homophone_stage(3),))

    assert before != after


def test_identical_configuration_keeps_fingerprints_stable() -> None:
    assert _fingerprints((_repair_stage(128),)) == _fingerprints((_repair_stage(128),))
    assert _fingerprints((_homophone_stage(2),)) == _fingerprints((_homophone_stage(2),))


def test_private_runtime_state_does_not_affect_fingerprint() -> None:
    repairer = LlamaCppQwenRepairer(model_path=Path("qwen.gguf"), max_tokens=128)
    before = _stable_configuration(repairer)

    repairer._model = object()

    assert _stable_configuration(repairer) == before


def test_max_tokens_change_leaves_earlier_stages_untouched_and_recomputes_later_ones() -> None:
    earlier = _UnrelatedStage()
    later = _UnrelatedStage()
    before = _fingerprints((earlier, _repair_stage(128), later))
    after = _fingerprints((earlier, _repair_stage(256), later))

    assert before[0] == after[0], "an unrelated earlier stage must keep its cache"
    assert before[1] != after[1], "the repair stage must recompute"
    assert before[2] != after[2], "cumulative fingerprints of later stages must change"


@dataclass
class _ContractComponent:
    credential: str = field(
        default="simulated-credential-value", metadata={"cache_fingerprint": False}
    )
    max_tokens: int = 128
    min_token_chars: int = 2
    secret_detection_threshold: float = 0.75
    credential_check_enabled: bool = True
    key: str = "business-key"
    _runtime_state: object = field(default=None, init=False, repr=False)


def test_explicitly_excluded_fields_are_not_serialized() -> None:
    serialized = json.dumps(
        _stable_configuration(_ContractComponent()),
        ensure_ascii=True,
        sort_keys=True,
    )

    assert '"credential":' not in serialized
    assert "simulated-credential-value" not in serialized
    assert "max_tokens" in serialized


def test_excluded_field_value_changes_do_not_affect_fingerprint() -> None:
    first = _fingerprints((_ContractComponent(credential="aaa"),))
    second = _fingerprints((_ContractComponent(credential="bbb"),))

    assert first == second


def test_unmarked_public_fields_participate_by_default() -> None:
    @dataclass
    class _TokenNamedComponent:
        hf_token: str = "value-a"

    assert _fingerprints((_TokenNamedComponent("value-a"),)) != _fingerprints(
        (_TokenNamedComponent("value-b"),)
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"max_tokens": 256},
        {"min_token_chars": 3},
        {"secret_detection_threshold": 0.5},
        {"credential_check_enabled": False},
        {"key": "other-key"},
    ],
)
def test_credential_like_names_alone_do_not_exclude_fields(
    changes: dict[str, object],
) -> None:
    baseline = _ContractComponent()
    changed = _ContractComponent(**changes)

    assert _fingerprints((baseline,)) != _fingerprints((changed,))


def test_private_runtime_state_does_not_affect_contract_fingerprint() -> None:
    component = _ContractComponent()
    before = _stable_configuration(component)

    component._runtime_state = object()

    assert _stable_configuration(component) == before


@dataclass
class _ContainerComponent:
    items: list[int] = field(default_factory=list)
    mapping: dict[str, int] = field(default_factory=dict)
    tags: set[str] = field(default_factory=set)
    scalar: int = 1


def test_container_fields_keep_existing_exclusion_strategy() -> None:
    serialized = json.dumps(
        _stable_configuration(_ContainerComponent()),
        ensure_ascii=True,
        sort_keys=True,
    )

    assert "items" not in serialized
    assert "mapping" not in serialized
    assert "tags" not in serialized
    assert "scalar" in serialized


def test_non_dataclass_values_keep_existing_strategy() -> None:
    assert _stable_configuration(None) is None
    assert _stable_configuration(7) == 7
    assert _stable_configuration(True) is True
    assert _stable_configuration(Path("qwen.gguf")) == "qwen.gguf"
    assert _stable_configuration(_Level.LOW) == "low"
    assert _stable_configuration((1, "a")) == [1, "a"]
    assert _stable_configuration([1, 2]) == {"type": "list"}
    assert _stable_configuration({"a": 1}) == {"type": "dict"}
    assert _stable_configuration({1}) == {"type": "set"}


@dataclass
class _CredentialBearingComponent:
    api_token: str = field(
        default="sk-secret-token-value", metadata={"cache_fingerprint": False}
    )
    api_key: str = field(
        default="secret-api-key-value", metadata={"cache_fingerprint": False}
    )
    openai_api_key: str = field(
        default="secret-compound-api-key-value", metadata={"cache_fingerprint": False}
    )
    password: str = field(
        default="secret-password-value", metadata={"cache_fingerprint": False}
    )
    authorization: str = field(
        default="Bearer secret-token-value", metadata={"cache_fingerprint": False}
    )
    max_tokens: int = 128


def test_credential_fields_are_not_serialized_into_configuration() -> None:
    serialized = json.dumps(
        _stable_configuration(_CredentialBearingComponent()),
        ensure_ascii=True,
        sort_keys=True,
    )

    assert "sk-secret-token-value" not in serialized
    assert "secret-api-key-value" not in serialized
    assert "secret-compound-api-key-value" not in serialized
    assert "secret-password-value" not in serialized
    assert "Bearer secret-token-value" not in serialized
    assert "api_token" not in serialized
    assert "api_key" not in serialized
    assert "password" not in serialized
    assert "authorization" not in serialized
    assert "max_tokens" in serialized


def test_credential_value_changes_do_not_affect_fingerprint() -> None:
    first = _fingerprints((_CredentialBearingComponent(api_token="aaa"),))
    second = _fingerprints((_CredentialBearingComponent(api_token="bbb"),))

    assert first == second


def _v0_stable_configuration(value: object) -> object:
    """Frozen replica of the pre-fix (HEAD/V0) serialization.

    Identical to the current ``_stable_configuration`` except that any
    dataclass field whose name contains "token" was excluded from the
    fingerprint. Used to verify that caches written before the fix remain
    readable without depending on a git checkout.
    """
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_v0_stable_configuration(item) for item in value]
    if isinstance(value, list | dict | set):
        return {"type": type(value).__name__}
    if is_dataclass(value):
        configuration: dict[str, object] = {
            "type": f"{type(value).__module__}.{type(value).__qualname__}",
            "implementation": _implementation_digest(type(value)),
        }
        for item in fields(value):
            if item.name.startswith("_") or "token" in item.name.lower():
                continue
            field_value = getattr(value, item.name)
            if isinstance(field_value, list | dict | set):
                continue
            configuration[item.name] = _v0_stable_configuration(field_value)
        _add_environment_identity(configuration, value)
        return configuration
    configuration = {
        "type": f"{type(value).__module__}.{type(value).__qualname__}",
        "implementation": _implementation_digest(type(value)),
    }
    _add_environment_identity(configuration, value)
    return configuration


def _v0_fingerprints(stages: tuple[object, ...]) -> tuple[str, ...]:
    return _cumulative_stage_fingerprints("ns", stages, audio_normalizer=None)


def test_v0_semantics_missed_the_two_business_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _fingerprints((_repair_stage(128),)) != _fingerprints((_repair_stage(256),))
    assert _fingerprints((_homophone_stage(2),)) != _fingerprints((_homophone_stage(3),))

    monkeypatch.setattr(runner, "_stable_configuration", _v0_stable_configuration)

    assert _v0_fingerprints((_repair_stage(128),)) == _v0_fingerprints(
        (_repair_stage(256),)
    ), "V0 ignored max_tokens: the original defect"
    assert _v0_fingerprints((_homophone_stage(2),)) == _v0_fingerprints(
        (_homophone_stage(3),)
    ), "V0 ignored min_token_chars: the original defect"


def test_v0_fingerprint_compatibility_for_unaffected_stages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stages = (_whisper_stage(), _reviewed_stage(), _alignment_stage())

    v2 = _fingerprints(stages)
    monkeypatch.setattr(runner, "_stable_configuration", _v0_stable_configuration)

    assert _v0_fingerprints(stages) == v2


def test_v0_fingerprint_matrix_across_enablement_combinations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    combinations = {
        "both": (False, False, False, True, True, True),
        "qwen_only": (False, False, False, True, True),
        "homophone_only": (False, False, False, True, True),
        "neither": (False, False, False, False),
    }

    for combo, expected_changed in combinations.items():
        stages = _combo_stages(combo)
        v2 = _fingerprints(stages)
        with monkeypatch.context() as patch:
            patch.setattr(runner, "_stable_configuration", _v0_stable_configuration)
            v0 = _v0_fingerprints(stages)

        assert len(v0) == len(v2) == len(expected_changed)
        for index, changed in enumerate(expected_changed):
            if changed:
                assert v0[index] != v2[index], f"{combo}: stage {index} must change"
            else:
                assert v0[index] == v2[index], f"{combo}: stage {index} must stay cached"


def _combo_stages(combo: str) -> tuple[object, ...]:
    reviewed = _reviewed_stage()
    alignment = _alignment_stage()
    builder = _builder_stage()
    if combo == "both":
        return (
            _whisper_stage(),
            reviewed,
            alignment,
            _repair_stage(128),
            _homophone_stage(2),
            builder,
        )
    if combo == "qwen_only":
        return (_whisper_stage(), reviewed, alignment, _repair_stage(128), builder)
    if combo == "homophone_only":
        return (_whisper_stage(), reviewed, alignment, _homophone_stage(2), builder)
    return (_whisper_stage(), reviewed, alignment, builder)


def _context(tmp_path: Path, run_id: str) -> PipelineContext:
    return PipelineContext(
        run_id=run_id,
        document=Document(source_path=tmp_path / "sample.mp3"),
        working_directory=tmp_path,
    )


def _cache_runner(cache: LocalPipelineContextCache) -> SubtitlePipelineRunner:
    """A runner carrying only the cache needed for prefix lookups."""
    return SubtitlePipelineRunner(
        audio_loader=object(),
        transcriber=object(),
        builder=object(),
        writer=object(),
        cache=cache,
    )


@pytest.mark.parametrize(
    ("combo", "expected_hits", "expected_prefix"),
    [
        ("both", (True, True, True, False, False, False), 2),
        ("qwen_only", (True, True, True, False, False), 2),
        ("homophone_only", (True, True, True, False, False), 2),
        ("neither", (True, True, True, True), 3),
    ],
)
def test_disk_cache_written_with_v0_fingerprints_reads_with_v2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    combo: str,
    expected_hits: tuple[bool, ...],
    expected_prefix: int,
) -> None:
    cache = LocalPipelineContextCache(root_directory=tmp_path / "cache")
    audio_digest = sha256(b"compatibility-audio").hexdigest()
    stages = _combo_stages(combo)
    contexts = [_context(tmp_path, f"run-{index}") for index in range(len(stages))]

    v2_fingerprints = _fingerprints(stages)
    monkeypatch.setattr(runner, "_stable_configuration", _v0_stable_configuration)
    v0_fingerprints = _v0_fingerprints(stages)

    for fingerprint, context in zip(v0_fingerprints, contexts):
        cache.save_context(audio_digest, fingerprint, context)

    hits = tuple(
        cache.load_context(audio_digest, fingerprint) is not None
        for fingerprint in v2_fingerprints
    )

    assert hits == expected_hits
    cached_index, cached_context = _cache_runner(cache)._longest_cached_context(
        audio_digest, v2_fingerprints
    )
    assert cached_index == expected_prefix
    assert cached_context == contexts[expected_prefix]
    loaded = cache.load_context(audio_digest, v2_fingerprints[0])
    assert loaded == contexts[0], "a prefix hit must still restore its context"


def test_video_level_fingerprint_compatibility_with_real_audio_normalizer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    normalizer = FFmpegAudioNormalizer()
    stages = _combo_stages("both")

    def video_fingerprints() -> tuple[str, ...]:
        return _cumulative_stage_fingerprints(
            "ns",
            stages,
            audio_normalizer=normalizer,
            source_preprocessor=normalizer,
        )

    v2 = video_fingerprints()
    with monkeypatch.context() as patch:
        patch.setattr(runner, "_stable_configuration", _v0_stable_configuration)
        v0 = video_fingerprints()

    audio_level = _cumulative_stage_fingerprints(
        "ns", stages, audio_normalizer=normalizer
    )
    assert v2 != audio_level, "the source_preprocessor parameter must participate"
    assert v0[:3] == v2[:3], "stages before the repairer keep their video cache"
    assert v0[3] != v2[3], "the repair stage must recompute at video level"
    assert v0[4] != v2[4], "the homophone stage must recompute at video level"
    assert v0[5] != v2[5], "the builder stage cumulative fingerprint must change"

    cache = LocalPipelineContextCache(root_directory=tmp_path / "video-cache")
    video_digest = sha256(b"video-digest").hexdigest()
    contexts = [
        _context(tmp_path, f"video-run-{index}") for index in range(len(stages))
    ]
    for fingerprint, context in zip(v0, contexts):
        cache.save_context(video_digest, fingerprint, context)

    cached_index, cached_context = _cache_runner(cache)._longest_cached_context(
        video_digest, v2
    )
    assert cached_index == 2
    assert cached_context == contexts[2]