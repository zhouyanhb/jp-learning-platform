from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import wave

import pytest

from jp_learning_platform.domain import Document, PipelineContext, Subtitle, TimeRange
from jp_learning_platform.workflow import automatic_subtitle_onset_stage as onset


@pytest.mark.parametrize(
    "singleton_start, expected_start",
    [(1.8, 1.8), (1.85, 1.85), (1.7, 1.8), (2.1, 2), (1.91, 2), (None, 2)],
)
def test_onset_only_advances_matching_recognizable_non_overlapping_cue(
    tmp_path, monkeypatch, singleton_start, expected_start,
):
    source = tmp_path / "audio.wav"
    source.write_bytes(b"audio")
    cues = (
        Subtitle(1, "前", TimeRange(0, 1)),
        Subtitle(2, "次", TimeRange(2, 3)),
        Subtitle(3, "後", TimeRange(3, 4)),
    )
    context = PipelineContext("test", Document(source, (), cues), tmp_path)
    assert onset.AutomaticSubtitleOnsetStage().run(
        replace(context, document=replace(context.document, subtitles=cues[1:]))
    ).data["pairs"] == 0
    monkeypatch.setattr(onset, "check_automatic_subtitle_onset_dependencies", lambda: "/local/bin/mfa")
    phone = "ts"

    def run(args, **kwargs):
        if args[0] == "ffmpeg":
            with wave.open(args[-1], "wb") as w:
                w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                w.writeframes(bytes(2 * 16000 * 4))
            return SimpleNamespace(returncode=0)
        corpus, output = Path(args[2]), Path(args[5])
        assert kwargs["env"]["PYTHONHASHSEED"] == "0"
        assert (corpus / "1.lab").read_text() == "前 次\n"
        assert not (corpus / "2.lab").exists()
        with wave.open(str(corpus / "1.wav")) as w:
            assert w.getframerate() == 16000
        output.mkdir()
        start = singleton_start if "singleton-" in str(corpus) else 1.8
        if start is None:
            return SimpleNamespace(returncode=0)
        (output / "1.json").write_text(json.dumps({"tiers": {
            "words": {"entries": [[0, 1, "前"], [start, 3, "次"]]},
            "phones": {"entries": [[start, start + .1, phone]]},
        }}))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(onset.subprocess, "run", run)
    stage = onset.AutomaticSubtitleOnsetStage()
    result = stage.run(context)
    assert result.data["mfa_python_hash_seed"] == "0"
    assert result.context.document.subtitles == (cues[0], replace(cues[1], time_range=TimeRange(expected_start, 3)), cues[2])
    if expected_start < 2:
        decision = result.data["decisions"][0]
        assert decision["advance_ms"] == round((2 - expected_start) * 1000)
        assert decision["batch_start_seconds"] == 1.8
        assert decision["singleton_start_seconds"] == singleton_start
    else:
        assert result.data["decisions"] == []
    phone = "spn"
    assert stage.run(context).context == context


def test_onset_rejects_recognizable_candidate_too_close_to_previous_end():
    assert not onset.AutomaticSubtitleOnsetStage._eligible(1.8, 2, 1.75)
    assert onset.AutomaticSubtitleOnsetStage._eligible(1.8, 2, 1.7)
