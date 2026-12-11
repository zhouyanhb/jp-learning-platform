"""The Whisper word-timestamp comparison is descriptive, deterministic-checked and never overwrites."""
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "experiments"))

import compare_whisper_word_timestamps as c  # noqa: E402


def W(word, start, end, probability=0.9):
    return SimpleNamespace(word=word, start=start, end=end, probability=probability)


def case(**over):
    base = {
        "id": "62", "group": "both", "audio": "a.mp3",
        "left_text": "資料の印刷、後回しになっていました。", "right_text": "すぐ取り掛かります。",
        "saved_left_end": 298.59, "saved_right_start": 298.59,
        "variants": [
            {"name": "cue_union", "input": {"start": 295.342, "end": 300.033}},
            {"name": "left_padding", "input": {"start": 294.992, "end": 300.033}},
            {"name": "right_padding", "input": {"start": 295.342, "end": 300.383}},
        ],
    }
    base.update(over)
    return base


GOOD = [W("資料", 0.0, 0.5), W("の", 0.5, 0.6), W("印刷", 0.6, 1.0), W("後回し", 1.0, 1.6),
        W("に", 1.6, 1.7), W("なっていました", 1.7, 2.6), W("すぐ", 2.5, 2.9), W("取り掛かります", 2.9, 3.8)]


@pytest.fixture
def files(tmp_path):
    (tmp_path / "a.mp3").write_bytes(b"audio")
    return tmp_path


def write_cases(tmp_path, cases, wrap=True):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"results": cases} if wrap else cases, ensure_ascii=False), encoding="utf-8")
    return path


def run(tmp_path, cases, words=GOOD, extra=(), wrap=True, out="out.json"):
    calls = []

    def factory():
        def transcribe(clip):
            calls.append(len(clip))
            return [SimpleNamespace(words=list(words))]
        return transcribe

    code = c.main([str(write_cases(tmp_path, cases, wrap)), "--root", str(tmp_path),
                   "--output", str(tmp_path / out), *extra],
                  transcribe_factory=factory, load_audio=lambda p: list(range(c.SAMPLE_RATE * 400)))
    return code, calls


def report(tmp_path, out="out.json"):
    return json.loads((tmp_path / out).read_text(encoding="utf-8"))


def test_maps_boundary_and_adds_window_start(files):
    code, _ = run(files, [case()])
    assert code == 0
    window = report(files)["cases"][0]["windows"][0]
    assert window["status"] == "mapped"
    # word times are relative to the clip; the window start (295.342) is added back
    assert window["left_word"] == "なっていました" and window["left_word_end"] == pytest.approx(297.942)
    assert window["right_word"] == "すぐ" and window["right_word_start"] == pytest.approx(297.842)
    assert window["signed_gap"] == pytest.approx(-0.1)          # overlap is reported, not repaired
    assert window["against_saved"]["right_start_minus_saved"] == pytest.approx(-0.748)


def test_clip_is_cut_by_the_registered_window(files):
    _, calls = run(files, [case()], extra=["--repeat", "1"])
    assert calls == [round((300.033 - 295.342) * 16000), round((300.033 - 294.992) * 16000),
                     round((300.383 - 295.342) * 16000)]


def test_word_crossing_the_boundary_is_not_split(files):
    words = [W("資料の印刷後回しになっていま", 0.0, 2.0), W("したすぐ", 2.0, 3.0), W("取り掛かります", 3.0, 3.8)]
    run(files, [case()], words=words)
    window = report(files)["cases"][0]["windows"][0]
    assert window["status"] == "word_crosses_boundary" and window["word"] == "したすぐ"
    assert "against_saved" in window and window["against_saved"] == {}


def test_rewritten_text_next_to_the_boundary_is_unmappable(files):
    words = [W("資料の印刷後回しになっていま", 0.0, 2.0), W("す", 2.0, 2.2), W("ぐ取り掛かります", 2.2, 3.8)]
    run(files, [case(right_text="すぐ取り掛かります")], words=words)
    # 'した' was heard as 'す': the last left character has no one-to-one match
    window = report(files)["cases"][0]["windows"][0]
    assert window["status"] == "boundary_unmappable" and window["reason"] == "anchor_not_found"


def test_empty_transcript_is_recorded(files):
    run(files, [case()], words=[])
    assert report(files)["cases"][0]["windows"][0]["status"] == "no_words"


def registry(tmp_path, entries, name="registry.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"cases": entries}, ensure_ascii=False), encoding="utf-8")
    return path


def run_with_registry(tmp_path, cases, entries, out="r.json"):
    def factory():
        return lambda clip: [SimpleNamespace(words=list(GOOD))]

    return c.main([str(write_cases(tmp_path, cases)), "--root", str(tmp_path), "--output", str(tmp_path / out),
                   "--registry", str(registry(tmp_path, entries, out + ".reg"))],
                  transcribe_factory=factory, load_audio=lambda p: [0] * (c.SAMPLE_RATE * 400))


def test_registry_points_give_distances_not_verdicts(files):
    import hashlib
    entry = {"audio_sha256": hashlib.sha256(b"audio").hexdigest(), "listening_points": [
        {"side": "right_start", "time": 298.4, "version_id": "adv-1", "play_interval": [298.4, 300.0], "usable": True},
        # an unusable version sitting exactly on the measured start must never be picked as "nearest"
        {"side": "right_start", "time": 297.842, "version_id": "late-40ms", "play_interval": [297.842, 300.0],
         "usable": False}]}
    assert run_with_registry(files, [case()], {"62": entry}) == 0
    data = report(files, "r.json")["cases"][0]
    assert data["audio_identity"] == "verified" and data["registry"] == "entry"
    near = data["windows"][0]["against_saved"]["right_start_minus_nearest_usable"]
    assert near["usable_point"] == 298.4 and near["version_id"] == "adv-1"
    assert near["note"] == "worth listening, not a pass"
    assert [p["version_id"] for p in data["listening_points_excluded"]] == ["late-40ms"]
    assert "passed" not in json.dumps(data) and '"pass"' not in json.dumps(data)


def test_case_without_registry_entry_is_unconfirmed(files):
    assert run_with_registry(files, [case(), case(id="x")], {"62": {"listening_points": []}}) == 0
    cases = {c_["id"]: c_ for c_ in report(files, "r.json")["cases"]}
    assert cases["x"]["registry"] == "no_entry" and cases["x"]["audio_identity"] == "unconfirmed"


@pytest.mark.parametrize("entries", [
    {"nope": {"listening_points": []}},                                              # id not a case
    {"62": {"audio_sha256": "0" * 64}},                                              # digest mismatch
    {"62": {"listening_points": [{"side": "middle", "time": 1.0, "version_id": "v", "usable": True}]}},
    {"62": {"listening_points": [{"side": "left_end", "time": 1.0, "usable": True}]}},       # no version id
    {"62": {"listening_points": [{"side": "left_end", "time": 1.0, "version_id": "v"}]}},    # usable missing
])
def test_bad_registry_exits_two(files, entries):
    assert run_with_registry(files, [case()], entries) == 2


def test_real_run_needs_a_local_model_directory_and_a_registry(files, capsys):
    cases = str(write_cases(files, [case()]))
    out = str(files / "x.json")
    assert c.main([cases, "--root", str(files), "--output", out]) == 2                      # no model
    assert c.main([cases, "--root", str(files), "--output", out, "--model", "large-v3"]) == 2  # a name, not a directory
    model = files / "model"
    model.mkdir()
    assert c.main([cases, "--root", str(files), "--output", out, "--model", str(model)]) == 2  # no registry
    assert not (files / "x.json").exists()


def test_report_records_model_file_digests_for_a_local_directory(files):
    model = files / "model"
    model.mkdir()
    (model / "model.bin").write_bytes(b"weights")

    def factory():
        return lambda clip: [SimpleNamespace(words=list(GOOD))]

    c.main([str(write_cases(files, [case()])), "--root", str(files), "--output", str(files / "m.json"),
            "--model", str(model)], transcribe_factory=factory, load_audio=lambda p: [0] * (c.SAMPLE_RATE * 400))
    import hashlib
    assert report(files, "m.json")["model_files"] == {"model.bin": hashlib.sha256(b"weights").hexdigest()}


def test_repeated_anchor_is_not_unique(files):
    words = GOOD + [W("なっていました", 4.0, 4.5), W("すぐ", 4.5, 4.8), W("取り掛かります", 4.8, 5.4)]
    run(files, [case()], words=words)
    window = report(files)["cases"][0]["windows"][0]
    assert window["status"] == "boundary_unmappable"
    assert window["reason"] == "anchor_not_unique" and window["anchor_matches"] == 2


def test_rewrite_far_from_the_boundary_does_not_block_mapping(files):
    words = [W("資料", 0, 0.4), W("のーいんさつ", 0.4, 1.4), W("後回しになっていました", 1.4, 2.6),
             W("すぐ", 2.6, 2.9), W("取り掛かります", 2.9, 3.8)]
    run(files, [case()], words=words)
    assert report(files)["cases"][0]["windows"][0]["status"] == "mapped"


def test_short_left_text_shortens_the_anchor(files):
    words = [W("はい", 0.1, 0.6), W("じゃあ", 0.7, 1.0), W("さっきの", 1.0, 1.4)]
    run(files, [case(id="108", left_text="はい", right_text="じゃあさっきのところだけ調整してくれる")],
        words=words)
    window = report(files)["cases"][0]["windows"][0]
    assert window["anchor_left"] == "はい" and window["anchor_right"] == "じゃあさ"
    assert window["status"] == "mapped" and window["left_word"] == "はい"


def test_repeat_difference_names_the_part_and_keeps_all_runs(files):
    state = {"n": 0}

    def factory():
        def transcribe(clip):
            state["n"] += 1
            words = [W(w.word, w.start, w.end, 0.9 if state["n"] % 2 else 0.8) for w in GOOD]
            return [SimpleNamespace(words=words)]
        return transcribe

    code = c.main([str(write_cases(files, [case()])), "--root", str(files), "--output", str(files / "d.json")],
                  transcribe_factory=factory, load_audio=lambda p: [0] * (c.SAMPLE_RATE * 400))
    window = report(files, "d.json")["cases"][0]["windows"][0]
    assert code == 1 and window["repeat_differs"]
    assert window["repeat_difference"] == {"text": False, "times": False, "probability": True}
    assert len(window["repeat_runs"]) == 2


def test_repeat_difference_sets_exit_one(files):
    state = {"n": 0}

    def factory():
        def transcribe(clip):
            state["n"] += 1
            words = list(GOOD)
            if state["n"] % 2 == 0:
                words[-1] = W("取り掛かります", 2.9, 3.9)
            return [SimpleNamespace(words=words)]
        return transcribe

    code = c.main([str(write_cases(files, [case()])), "--root", str(files), "--output",
                   str(files / "o.json")], transcribe_factory=factory,
                  load_audio=lambda p: [0] * (c.SAMPLE_RATE * 400))
    assert code == 1 and report(files, "o.json")["cases"][0]["windows"][0]["repeat_differs"]


def test_identity_error_and_unconfirmed(files):
    import hashlib
    good = hashlib.sha256(b"audio").hexdigest()
    assert run(files, [case(audio_sha256="0" * 64)])[0] == 2
    assert run(files, [case(audio_sha256=good)], out="v.json")[0] == 0
    assert report(files, "v.json")["cases"][0]["audio_identity"] == "verified"
    run(files, [case()], out="u.json")
    assert report(files, "u.json")["cases"][0]["audio_identity"] == "unconfirmed"


@pytest.mark.parametrize("mutation", [
    {"audio": "missing.mp3"}, {"left_text": "。"}, {"variants": []},
    {"variants": [{"name": "cue_union", "input": {"start": 5, "end": 4}}]},
])
def test_input_problems_exit_two(files, mutation):
    assert run(files, [case(**mutation)])[0] == 2


def test_duplicate_ids_and_plain_list_input(files):
    assert run(files, [case(), case()])[0] == 2
    assert run(files, [case()], wrap=False, out="p.json")[0] == 0


def test_never_overwrites_and_rejects_the_case_file_as_output(files):
    (files / "exists.json").write_text("keep", encoding="utf-8")
    assert run(files, [case()], out="exists.json")[0] == 2
    assert (files / "exists.json").read_text() == "keep"
    path = write_cases(files, [case()])
    assert c.main([str(path), "--root", str(files), "--output", str(path)],
                  transcribe_factory=lambda: None, load_audio=lambda p: []) == 2


def test_runtime_error_is_exit_three(files):
    def factory():
        def transcribe(clip):
            raise RuntimeError("decoder failed")
        return transcribe

    code = c.main([str(write_cases(files, [case()])), "--root", str(files), "--output",
                   str(files / "e.json")], transcribe_factory=factory, load_audio=lambda p: [0] * 16000 * 400)
    assert code == 3 and not (files / "e.json").exists()


def test_report_records_settings_and_digests(files):
    run(files, [case()])
    data = report(files)
    assert data["settings"]["vad_filter"] is False and data["settings"]["temperature"] == 0.0
    assert len(data["script_sha256"]) == 64 and len(data["cases_sha256"]) == 64
    assert "no pass/fail" in data["note"]


def test_extra_character_between_the_boundary_characters_is_unmappable(files):
    # both boundary characters match, but the transcript inserted 'え' between them
    words = [W("資料の印刷後回しになっていました", 0.0, 2.0), W("え", 2.0, 2.2), W("すぐ取り掛かります", 2.2, 3.8)]
    run(files, [case()], words=words)
    assert report(files)["cases"][0]["windows"][0]["status"] == "boundary_unmappable"


def test_mapped_word_whose_time_crosses_the_old_boundary_keeps_raw_times(files):
    words = [*GOOD[:-2], W("すぐ", 2.5, 3.4), W("取り掛かります", 3.4, 3.8)]
    run(files, [case()], words=words)
    against = report(files)["cases"][0]["windows"][0]["against_saved"]
    assert against["right_word_spans_saved_boundary"] is True      # 297.842 < 298.59 < 298.742
    assert against["left_word_spans_saved_boundary"] is False      # 297.942 < 298.59
    window = report(files)["cases"][0]["windows"][0]
    assert window["right_word_start"] == pytest.approx(297.842)   # raw, not clamped


def test_word_entirely_before_the_boundary_does_not_span_it():
    mapped = {
        "status": "mapped", "left_word_start": 1., "left_word_end": 2.,
        "right_word_start": 2.1, "right_word_end": 2.2,
    }
    result = c.compare_with_saved(mapped, {"saved_left_end": 3., "saved_right_start": 3.2})
    assert not result["right_word_spans_saved_boundary"]
    assert result["right_word_relative_to_saved_left_end"] == "before"


def test_model_numeric_scalars_write_as_json(files):
    import numpy as np

    words = [W(w.word, np.float64(w.start), np.float64(w.end)) for w in GOOD]
    assert run(files, [case()], words=words)[0] == 0
    assert report(files)["cases"][0]["windows"][0]["status"] == "mapped"


def test_registry_rejects_a_time_that_differs_from_the_bound_playback_interval(files):
    entry = {"listening_points": [{"side": "left_end", "version_id": "v",
             "time": 1., "usable": True, "play_interval": [0., 2.]}]}
    assert run_with_registry(files, [case()], {"62": entry}) == 2


def test_window_outside_decoded_audio_is_an_input_error(files):
    code = c.main([str(write_cases(files, [case()])), "--root", str(files),
                   "--output", str(files / "out.json")],
                  transcribe_factory=lambda: lambda _: pytest.fail("invalid window decoded"),
                  load_audio=lambda _: [0] * 16000)
    assert code == 2
    assert not (files / "out.json").exists()


def test_strict_registry_rejects_missing_case(files):
    with pytest.raises(c.CaseError, match="missing registry cases"):
        c.load_registry(registry(files, {}), [case()], require_all=True)
    with pytest.raises(c.CaseError, match="SHA-256"):
        c.load_registry(registry(files, {"62": {}}), [case()], require_all=True)


def test_text_crossing_word_is_not_given_start_or_end_times(files):
    words = [W("資料の印刷後回しになっていま", 0.0, 2.0), W("したすぐ", 2.0, 3.0), W("取り掛かります", 3.0, 3.8)]
    run(files, [case()], words=words)
    window = report(files)["cases"][0]["windows"][0]
    assert window["status"] == "word_crosses_boundary"
    assert "left_word_end" not in window and "right_word_start" not in window


def test_report_states_the_frozen_rules(files):
    run(files, [case()])
    rules = report(files)["frozen_rules"]
    assert set(rules) == {"windows", "time_conversion", "text_normalization", "mapping", "repeat_check"}
    assert "anchor" in rules["mapping"] and "exactly once" in rules["mapping"]


def test_real_run_loads_the_model_offline_from_the_given_directory(files, monkeypatch):
    seen = {}

    class FakeModel:
        def __init__(self, path, **kwargs):
            seen["path"], seen["kwargs"] = path, kwargs
            import os
            seen["offline_env"] = os.environ.get("HF_HUB_OFFLINE")

        def transcribe(self, clip, **settings):
            seen["settings"] = settings
            return iter([SimpleNamespace(words=list(GOOD))]), None

    fake = SimpleNamespace(__version__="9.9", WhisperModel=FakeModel,
                           decode_audio=lambda path, sampling_rate: [0] * (sampling_rate * 400))
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    monkeypatch.setitem(sys.modules, "ctranslate2", SimpleNamespace(__version__="4.0"))
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    model = files / "model"
    model.mkdir()
    (model / "model.bin").write_bytes(b"weights")
    code = c.main([str(write_cases(files, [case()])), "--root", str(files), "--output", str(files / "real.json"),
                   "--model", str(model), "--registry", str(registry(files, {
                       "62": {"audio_sha256": hashlib.sha256(b"audio").hexdigest(), "listening_points": []},
                   }))])
    assert code == 0
    assert seen["path"] == str(model) and seen["kwargs"]["local_files_only"] is True
    assert seen["offline_env"] == "1"
    assert seen["settings"]["vad_filter"] is False and seen["settings"]["word_timestamps"] is True
    data = report(files, "real.json")
    assert data["versions"] == {"faster_whisper": "9.9", "ctranslate2": "4.0"}
    assert data["offline"] == {"local_files_only": True, "HF_HUB_OFFLINE": "1"}
