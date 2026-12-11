from __future__ import annotations

from io import StringIO
from pathlib import Path
import tomllib

import jp_learning_platform
from jp_learning_platform.__main__ import _build_homophone_resolver, build_parser, main
from jp_learning_platform.infrastructure import (
    BertHomophoneResolver,
    DEFAULT_HOMOPHONE_MODEL_ID,
    DEFAULT_HOMOPHONE_SCORE_MARGIN,
    DEFAULT_HOMOPHONE_TOP_K,
)


def test_package_exposes_release_version() -> None:
    pyproject_path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))

    assert pyproject["project"]["version"] == "1.0.0"
    assert jp_learning_platform.__version__ == pyproject["project"]["version"]
    assert pyproject["project"]["optional-dependencies"]["homophone"] == [
        "transformers>=4.39",
        "torch>=2.0",
        "sudachipy>=0.6",
        "sudachidict-core>=2024.1",
        "fugashi>=1.3",
        "unidic-lite>=1.0",
    ]


def test_module_entrypoint_returns_success() -> None:
    output = StringIO()

    assert main((), stdout=output) == 0

    result = output.getvalue()
    assert "jp-learning-platform 1.0.0" in result
    assert "Version 1.0 subtitle pipeline" in result
    assert "Qwen" not in result
    assert "Subtitle Writer" in result


def test_module_entrypoint_reports_version() -> None:
    output = StringIO()

    assert main(("--version",), stdout=output) == 0
    assert output.getvalue() == "jp-learning-platform 1.0.0\n"


def test_transcribe_command_defaults_output_directory() -> None:
    args = build_parser().parse_args(("transcribe", "audio.mp3"))

    assert args.output_dir == Path("output")
    assert not args.export_srt
    assert args.model_size == "turbo"
    assert args.device == "cpu"
    assert args.compute_type == "int8"
    assert args.enable_whisperx
    assert not args.enable_homophone_resolver
    assert not args.enable_homophone_context_probe_audit
    assert args.homophone_model_id == DEFAULT_HOMOPHONE_MODEL_ID
    assert args.homophone_top_k == DEFAULT_HOMOPHONE_TOP_K
    assert args.homophone_score_margin == DEFAULT_HOMOPHONE_SCORE_MARGIN


def test_transcribe_command_accepts_optional_srt_export() -> None:
    args = build_parser().parse_args(("transcribe", "audio.mp3", "--export-srt"))

    assert args.export_srt


def test_transcribe_rejects_using_one_speaker_reference_for_a_directory(tmp_path) -> None:
    error = StringIO()
    reference = tmp_path / "reference.md"
    reference.write_text("女：はい。\n男：じゃあ、確認してください。", encoding="utf-8")
    assert main(
        ("transcribe", str(tmp_path), "--sentence-boundary-reference", str(reference)),
        stderr=error,
    ) == 1
    assert "requires a single input file" in error.getvalue()


def test_transcribe_command_accepts_asr_model_options() -> None:
    args = build_parser().parse_args(
        (
            "transcribe",
            "audio.mp3",
            "--model-size",
            "small",
            "--device",
            "cuda",
            "--compute-type",
            "float16",
        )
    )

    assert args.model_size == "small"
    assert args.device == "cuda"
    assert args.compute_type == "float16"


def test_transcribe_command_accepts_quality_stage_options() -> None:
    args = build_parser().parse_args(
        (
            "transcribe",
            "audio.mp3",
            "--enable-whisperx",
            "--whisperx-language",
            "ja",
        )
    )

    assert args.enable_whisperx
    assert args.whisperx_language == "ja"


def test_transcribe_command_can_disable_whisperx() -> None:
    args = build_parser().parse_args(
        ("transcribe", "audio.mp3", "--disable-whisperx")
    )

    assert not args.enable_whisperx


def test_transcribe_command_accepts_homophone_resolver_options() -> None:
    args = build_parser().parse_args(
        (
            "transcribe",
            "audio.mp3",
            "--enable-homophone-resolver",
            "--enable-homophone-context-probe-audit",
            "--homophone-model-id",
            "custom/japanese-bert",
            "--homophone-top-k",
            "40",
            "--homophone-score-margin",
            "0.05",
        )
    )

    assert args.enable_homophone_resolver
    assert args.enable_homophone_context_probe_audit
    assert args.homophone_model_id == "custom/japanese-bert"
    assert args.homophone_top_k == 40
    assert args.homophone_score_margin == 0.05


def test_transcribe_command_uses_no_homophone_resolver_by_default() -> None:
    args = build_parser().parse_args(("transcribe", "audio.mp3"))

    assert _build_homophone_resolver(args) is None


def test_transcribe_command_can_enable_homophone_resolver() -> None:
    args = build_parser().parse_args(
        (
            "transcribe",
            "audio.mp3",
            "--enable-homophone-resolver",
            "--enable-homophone-context-probe-audit",
            "--homophone-model-id",
            "custom/japanese-bert",
            "--homophone-top-k",
            "40",
            "--homophone-score-margin",
            "0.05",
        )
    )

    resolver = _build_homophone_resolver(args)

    assert isinstance(resolver, BertHomophoneResolver)
    assert resolver.model_id == "custom/japanese-bert"
    assert resolver.top_k == 40
    assert resolver.score_margin == 0.05
    assert resolver.enable_context_probe_audit


def test_cli_homophone_resolver_does_not_enable_experimental_dependency_gate():
    from jp_learning_platform.__main__ import build_parser, _build_homophone_resolver
    args=build_parser().parse_args(['transcribe','audio.mp3','--enable-homophone-resolver'])
    resolver=_build_homophone_resolver(args)
    assert resolver is not None
    assert resolver.syntax_verifier is None
    assert resolver.dependency_audit_only is True


def test_homophone_cli_defaults_to_review_only_and_requires_explicit_application():
    parser = build_parser()
    args = parser.parse_args(['transcribe', 'audio.mp3', '--enable-homophone-resolver'])
    assert _build_homophone_resolver(args).apply_automatically is False
    args = parser.parse_args(['transcribe', 'audio.mp3', '--enable-homophone-resolver', '--apply-homophone-corrections'])
    assert _build_homophone_resolver(args).apply_automatically is True
