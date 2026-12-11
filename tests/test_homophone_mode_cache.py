"""Switching homophone application mode must invalidate the right cache entries."""
from jp_learning_platform.infrastructure.homophone_resolver import BertHomophoneResolver
from jp_learning_platform.workflow.homophone_stage import HomophoneResolutionStage
from jp_learning_platform.workflow.reviewed_subtitle_timing_stage import (
    ReviewedSubtitleTimingStage,
)
from jp_learning_platform.workflow.subtitle_pipeline_runner import (
    _cumulative_stage_fingerprints,
)


def _fingerprints(apply_automatically: bool) -> tuple[str, ...]:
    earlier = ReviewedSubtitleTimingStage('{"version":1,"recordings":[]}')
    later = ReviewedSubtitleTimingStage('{"version":1,"recordings":[]}')
    homophone = HomophoneResolutionStage(
        resolver=BertHomophoneResolver(apply_automatically=apply_automatically)
    )
    return _cumulative_stage_fingerprints(
        "test", (earlier, homophone, later), audio_normalizer=None
    )


def test_mode_change_recomputes_homophone_and_later_stages_but_not_earlier_ones() -> None:
    review = _fingerprints(False)
    automatic = _fingerprints(True)
    assert review[0] == automatic[0]
    assert review[1] != automatic[1]
    assert review[2] != automatic[2]


def test_same_mode_gives_identical_fingerprints() -> None:
    assert _fingerprints(False) == _fingerprints(False)
    assert _fingerprints(True) == _fingerprints(True)


def _run_and_capture(tmp_path, capsys, *extra: str) -> str:
    from jp_learning_platform.__main__ import main

    try:
        main(["transcribe", str(tmp_path / "missing.mp3"), *extra])
    except Exception:  # the run itself may fail later; only the notice matters
        pass
    return capsys.readouterr().err


def test_run_states_the_homophone_mode(tmp_path, capsys) -> None:
    review = _run_and_capture(tmp_path, capsys, "--enable-homophone-resolver")
    assert "review-only" in review and "not changed" in review
    automatic = _run_and_capture(
        tmp_path, capsys, "--enable-homophone-resolver", "--apply-homophone-corrections"
    )
    assert "automatic application ENABLED" in automatic
    assert "Homophone resolver" not in _run_and_capture(tmp_path, capsys)
