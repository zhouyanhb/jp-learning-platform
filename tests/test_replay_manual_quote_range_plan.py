"""The manual-range replay excludes only what it is told to, reports the planner's own choice, and never overwrites."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "experiments"))

import replay_manual_quote_range_plan as r  # noqa: E402
from jp_learning_platform.infrastructure import word_subtitle_builder as w  # noqa: E402
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder  # noqa: E402

SHORT = "そうですねスムーズにご案内できるように空いた席のお皿は早く下げるようにします"
TEXT = SHORT + "それからお客様にはメニューをお渡ししてお待ちいただくようにお願いします"


@pytest.fixture(autouse=True)
def _no_real_sudachi(monkeypatch):
    monkeypatch.setattr(w, "_independent_conjunction_spans", lambda text: ())


class _NoMorphemes:
    def analyze(self, text):
        return ()


class _NoDependencies:
    def analyze_dependencies(self, text):
        return ()


def _builder():
    return WordSubtitleBuilder(analyzer=_NoMorphemes(), syntax_analyzer=_NoDependencies())


def _artifact(tmp_path, text=TEXT):
    words, t = [], 0.0
    for c in text:
        words.append({"text": c, "confidence": 1.0,
                      "time_range": {"start_seconds": round(t, 3), "end_seconds": round(t + .2, 3)}})
        t += .2
    sentence = {"text": text, "time_range": {"start_seconds": 0.0, "end_seconds": round(t, 3)},
                "words": words}
    data = {"context": {"document": {"segments": [
        {"position": 7, "text": text, "time_range": sentence["time_range"], "sentences": [sentence]}]}}}
    path = tmp_path / "a.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _registration(tmp_path, artifact, digest=None):
    digest = digest or hashlib.sha256(artifact.read_bytes()).hexdigest()
    path = tmp_path / "registration.json"
    path.write_text(json.dumps({"inputs": [{"recording": "R", "prebuilder_input": str(artifact),
                                            "sha256": digest}]}), encoding="utf-8")
    return path


def _cases(tmp_path, **overrides):
    case = {"label": "c", "recording": "R", "segment": 7, "sentence_index": 0,
            "contains": "そうですね", "range": [0, 20]}
    case.update(overrides)
    path = tmp_path / "cases.json"
    path.write_text(json.dumps([case], ensure_ascii=False), encoding="utf-8")
    return path


def _replay(tmp_path, digest=None, **overrides):
    artifact = _artifact(tmp_path)
    out = tmp_path / f"out{len(list(tmp_path.glob('out*.json')))}.json"
    status = r.main([str(_cases(tmp_path, **overrides)), "--registration",
                     str(_registration(tmp_path, artifact, digest)), "--output", str(out)],
                    builder=_builder(), syntax=_NoDependencies())
    return status, out


def _steps(out):
    return {s["step"]: s for s in json.loads(out.read_text(encoding="utf-8"))[0]["steps"]}


def _control(out):
    return json.loads(out.read_text(encoding="utf-8"))[0]["control"]


def test_baseline_has_cuts_the_range_would_cover(tmp_path):
    status, out = _replay(tmp_path, range=[0, 40])
    assert status == 0
    steps = _steps(out)
    assert any(0 < cut < 40 for cut in steps["baseline"]["chosen_cuts"])
    assert steps["baseline"]["excluded_offsets"] == []
    assert steps["range_only"]["cuts_removed_vs_baseline"]


def test_range_only_never_cuts_strictly_inside_the_range(tmp_path):
    _, out = _replay(tmp_path, range=[0, 40])
    steps = _steps(out)
    assert not any(0 < cut < 40 for cut in steps["range_only"]["chosen_cuts"])
    assert steps["range_only"]["excluded_offsets"] == list(range(1, 40))
    assert all(not 0 < c["offset"] < 40 for c in steps["range_only"]["boundaries_after_filter"])


def test_the_range_end_is_not_excluded(tmp_path):
    _, out = _replay(tmp_path)
    assert 20 not in _steps(out)["range_only"]["excluded_offsets"]


def test_the_sentence_is_located_by_recording_segment_and_index(tmp_path):
    assert _replay(tmp_path, segment=8)[0] == 2
    assert _replay(tmp_path, sentence_index=1)[0] == 2
    assert _replay(tmp_path, recording="other")[0] == 2


def test_contains_is_a_check_not_a_locator(tmp_path, capsys):
    assert _replay(tmp_path, contains="存在しない")[0] == 2
    assert "does not contain" in capsys.readouterr().err
    assert _replay(tmp_path, contains=None)[0] == 2  # present but empty is refused
    case_without = _cases(tmp_path)
    data = json.loads(case_without.read_text(encoding="utf-8"))
    del data[0]["contains"]
    case_without.write_text(json.dumps(data), encoding="utf-8")
    artifact = tmp_path / "a.json"
    status = r.main([str(case_without), "--registration", str(_registration(tmp_path, artifact)),
                     "--output", str(tmp_path / "ok.json")], builder=_builder(), syntax=_NoDependencies())
    assert status == 0


def test_a_registered_input_with_a_wrong_digest_is_an_input_error(tmp_path, capsys):
    status, out = _replay(tmp_path, digest="0" * 64)
    assert status == 2 and not out.exists()
    assert "digest differs" in capsys.readouterr().err


def test_extra_offsets_are_excluded_only_in_the_last_step(tmp_path):
    _, base = _replay(tmp_path)
    cut = _steps(base)["range_only"]["chosen_cuts"][0]
    second = tmp_path / "second.json"
    artifact = tmp_path / "a.json"
    status = r.main([str(_cases(tmp_path, extra_excluded_offsets=[cut])), "--registration",
                     str(_registration(tmp_path, artifact)), "--output", str(second)],
                    builder=_builder(), syntax=_NoDependencies())
    assert status == 0
    steps = _steps(second)
    assert cut in steps["range_only"]["chosen_cuts"]
    assert cut not in steps["range_extra"]["chosen_cuts"]
    assert cut in steps["range_extra"]["excluded_offsets"]
    assert cut not in steps["range_only"]["excluded_offsets"]
    assert _control(second)["extra_offsets_selected_by_range_only"] == {str(cut): True}
    assert _control(second)["status"] == "as_planned"


def test_an_extra_offset_that_range_only_did_not_choose_is_a_deviation(tmp_path, capsys):
    status, out = _replay(tmp_path, extra_excluded_offsets=[3])
    assert status == 1  # reported, and distinct from input errors
    control = _control(out)
    assert control["status"] == "control_deviated"
    assert control["extra_offsets_selected_by_range_only"] == {"3": False}
    assert "extra offset 3 is not a cut chosen by range_only" in control["problems"]
    assert "control_deviated" in capsys.readouterr().out


def test_expected_range_only_cuts_must_match(tmp_path):
    _, base = _replay(tmp_path)
    actual = _steps(base)["range_only"]["chosen_cuts"]
    status, out = _replay(tmp_path, expected_range_only_cuts=[actual[0] + 1])
    assert status == 1 and _control(out)["status"] == "control_deviated"
    status, out = _replay(tmp_path, expected_range_only_cuts=actual)
    assert status == 0 and _control(out)["status"] == "as_planned"


def test_removed_and_added_cuts_are_reported_against_the_baseline(tmp_path):
    _, out = _replay(tmp_path, range=[0, 40])
    steps = _steps(out)
    baseline, ranged = set(steps["baseline"]["chosen_cuts"]), set(steps["range_only"]["chosen_cuts"])
    assert steps["range_only"]["cuts_removed_vs_baseline"] == sorted(baseline - ranged)
    assert steps["range_only"]["cuts_added_vs_baseline"] == sorted(ranged - baseline)


def test_boundaries_keep_both_safe_and_candidate_flags_and_say_whether_the_planner_ran(tmp_path):
    _, out = _replay(tmp_path)
    step = _steps(out)["baseline"]
    assert step["planner_called"] is True
    assert step["boundaries_after_filter"]
    assert all({"safe", "candidate_for_plan"} <= set(b) for b in step["boundaries_after_filter"])


def test_planner_not_called_is_not_shown_as_no_usable_cuts(tmp_path, monkeypatch):
    """A whole-sentence branch leaves candidate_for_plan unknown; safe cuts must still be listed."""
    rows = [{"index": i, "offset": i * 3, "left": "", "right": "", "priority": 1.0,
             "plan_priority": None, "safe": i != 2, "candidate_for_plan": None,
             "complete_clause": False, "chosen_cut": False} for i in range(5)]
    fake = {"branch": "whole_sentence (early return or a preserve-whole branch)", "max_chars": 42,
            "max_seconds": 10.0, "boundaries": rows,
            "cues": [{"text": TEXT, "start": 0.0, "end": 5.0}]}
    monkeypatch.setattr(r.probe, "probe_sentence", lambda *a, **k: fake)
    step = r._step_report(object(), None, None, {"range": [0, 1]}, "baseline")
    assert step["planner_called"] is False and step["whole_sentence_kept"] is True
    assert [b["offset"] for b in step["boundaries_after_filter"]] == [3, 9]
    assert all(b["safe"] and b["candidate_for_plan"] is None for b in step["boundaries_after_filter"])


def test_human_judgment_is_empty_unless_the_case_gives_one(tmp_path):
    _, out = _replay(tmp_path)
    candidates = _steps(out)["baseline"]["boundaries_after_filter"]
    assert candidates and all(c["human_judgment"] is None for c in candidates)
    offset = candidates[0]["offset"]
    status, out2 = _replay(tmp_path, judgments={str(offset): "unnatural"})
    assert status in (0, 1)
    judged = {c["offset"]: c["human_judgment"]
              for c in _steps(out2)["baseline"]["boundaries_after_filter"]}
    assert judged[offset] == "unnatural"
    assert [v for k, v in judged.items() if k != offset] == [None] * (len(judged) - 1)


def test_the_builders_safety_filter_is_restored_after_every_run(tmp_path):
    original = w._safe_display_boundary_indexes
    _replay(tmp_path)
    assert w._safe_display_boundary_indexes is original


def test_cues_report_length_and_limit_flags(tmp_path):
    _, out = _replay(tmp_path)
    for step in _steps(out).values():
        for cue in step["cues"]:
            assert cue["chars"] == len(cue["text"])
            assert cue["cue_exceeds_max_chars"] == (cue["chars"] > 42)
        assert "".join(c["text"] for c in step["cues"]) == TEXT


@pytest.mark.parametrize("bad", [
    {"range": [5, 5]}, {"range": [0]}, {"contains": ""}, {"extra_excluded_offsets": ["x"]},
    {"judgments": {"3": "fine"}}, {"judgments": {"x": "natural"}},
    {"segment": "7"}, {"recording": ""}, {"expected_range_only_cuts": "36"},
])
def test_bad_cases_are_input_errors(tmp_path, capsys, bad):
    # nothing is written when a case is refused
    status, out = _replay(tmp_path, **bad)
    assert status == 2 and not out.exists()
    assert "error:" in capsys.readouterr().err


def test_a_range_past_the_sentence_is_an_input_error(tmp_path):
    assert _replay(tmp_path, range=[0, 999])[0] == 2


def test_output_is_never_overwritten_and_is_not_an_input(tmp_path):
    artifact = _artifact(tmp_path)
    cases = _cases(tmp_path)
    registration = _registration(tmp_path, artifact)
    out = tmp_path / "out.json"
    out.write_text("keep", encoding="utf-8")
    common = ["--registration", str(registration)]
    assert r.main([str(cases), *common, "--output", str(out)],
                  builder=_builder(), syntax=_NoDependencies()) == 2
    assert out.read_text(encoding="utf-8") == "keep"
    before = cases.read_text(encoding="utf-8")
    assert r.main([str(cases), *common, "--output", str(cases)],
                  builder=_builder(), syntax=_NoDependencies()) == 2
    assert cases.read_text(encoding="utf-8") == before


def test_a_missing_parser_is_exit_three_and_writes_nothing(tmp_path):
    class Broken:
        def analyze_dependencies(self, text):
            raise RuntimeError("no ginza")

    artifact = _artifact(tmp_path)
    out = tmp_path / "out.json"
    status = r.main([str(_cases(tmp_path)), "--registration", str(_registration(tmp_path, artifact)),
                     "--output", str(out)], builder=_builder(), syntax=Broken())
    assert status == 3 and not out.exists()
