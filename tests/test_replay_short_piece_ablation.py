"""The ablation edits the LIVE planner source once and never re-implements its formula."""
import inspect
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "experiments"))

import probe_display_boundaries as probe  # noqa: E402
import replay_short_piece_ablation as ablation  # noqa: E402
from jp_learning_platform.infrastructure import word_subtitle_builder as w  # noqa: E402
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder  # noqa: E402

TEXT = "そうですねスムーズにご案内できるように空いた席のお皿は早く下げるようにしますですよねえ"
assert len(TEXT) == 43  # one over max_chars, so a cut is required


class _NoMorphemes:
    def analyze(self, text):
        return ()


class _NoDependencies:
    def analyze_dependencies(self, text):
        return ()


def _priorities(strong_early=True):
    def make(sentence, boundaries, syntax, max_chars=42):
        base = {i: -6.0 for i in range(1, len(boundaries) - 1)}
        if strong_early:
            base[5] = 6.0
        return base
    return make


@pytest.fixture(autouse=True)
def _stubs(monkeypatch):
    monkeypatch.setattr(w, "_independent_conjunction_spans", lambda text: ())
    # One strong early cut (after 5 chars), every other cut weak: the short-piece
    # term is what stops the early cut from winning.
    monkeypatch.setattr(w, "_display_boundary_priorities", _priorities())


def _builder():
    return WordSubtitleBuilder(analyzer=_NoMorphemes(), syntax_analyzer=_NoDependencies())


def _artifact(tmp_path, text=TEXT, name="a.json"):
    words, t = [], 0.0
    for c in text:
        words.append({"text": c, "confidence": 1.0,
                      "time_range": {"start_seconds": round(t, 3), "end_seconds": round(t + .2, 3)}})
        t += .2
    sentence = {"text": text, "time_range": {"start_seconds": 0.0, "end_seconds": round(t, 3)},
                "words": words}
    data = {"context": {"document": {"segments": [
        {"position": 0, "text": text, "time_range": sentence["time_range"], "sentences": [sentence]}]}}}
    path = tmp_path / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _sentence(path):
    return next(probe._load_sentences(path))[2]


def _analyse(tmp_path, text=TEXT):
    return ablation.analyse_sentence(_sentence(_artifact(tmp_path, text)), _builder(),
                                     ablation.ablated_planner(w), w)


def _planner_variant(tmp_path, monkeypatch, edits, name="variant.py", prelude=""):
    """Install a modified copy of the live planner whose source inspect can read."""
    source = inspect.getsource(w._select_display_plan)
    for old, new in edits:
        assert source.count(old) == 1, old
        source = source.replace(old, new)
    file = tmp_path / name
    file.write_text(prelude + source, encoding="utf-8")
    namespace = dict(w.__dict__)
    exec(compile(file.read_text(encoding="utf-8"), str(file), "exec"), namespace)
    monkeypatch.setattr(w, "_select_display_plan", namespace["_select_display_plan"])


def test_a_cut_moved_only_by_the_short_piece_term_is_reported(tmp_path):
    result = _analyse(tmp_path)
    assert result["status"] == "changed"
    assert "".join(result["real_cuts"]) == TEXT == "".join(result["without_term_cuts"])
    assert result["without_term_cuts"][0] == TEXT[:5]   # the early 5-character piece wins without the term
    assert len(result["real_cuts"][0]) >= 10


def test_a_sentence_the_term_does_not_decide_is_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "_display_boundary_priorities", _priorities(strong_early=False))
    assert _analyse(tmp_path)["status"] == "unchanged"


def test_sentences_the_planner_did_not_decide_say_why(tmp_path):
    result = _analyse(tmp_path, "はい。")
    assert result["status"] == "not_planned" and result["reason"]


def test_the_result_follows_the_live_planner_not_a_copy_of_its_formula(tmp_path, monkeypatch):
    """A planner that gained a term the copy never had: the answer must come from it."""
    assert _analyse(tmp_path)["status"] == "changed"          # live planner as shipped
    # Same planner minus its balance term, so the strong early cut wins even WITH the
    # short-piece term: removing that term then changes nothing. A formula copy that
    # still had the balance term would wrongly report "changed" here.
    _planner_variant(tmp_path, monkeypatch,
                     [("balance_cost = 12 * (chars / max_chars) ** 2", "balance_cost = 0")])
    assert _analyse(tmp_path)["status"] == "unchanged"


def test_the_edit_mechanism_itself_does_not_change_the_planner(tmp_path):
    """Replacing the term with itself must reproduce the live planner on recorded arguments."""
    record = {}
    with probe._recording(w, record):
        _builder()._display_cues(_sentence(_artifact(tmp_path)))
    call = record["_select_display_plan"][0]
    identity = ablation.ablated_planner(w, ablation.DEFAULT_NEEDLE, ablation.DEFAULT_NEEDLE)
    assert tuple(identity(*call["args"], **call["kwargs"])) == tuple(call["result"])


def test_a_planner_without_the_edit_point_stops_before_any_analysis(tmp_path, monkeypatch, capsys):
    _planner_variant(tmp_path, monkeypatch, [("max(0, 10 - chars) * 2", "0")], name="renamed.py")
    path = _artifact(tmp_path)
    out = tmp_path / "o.json"
    assert ablation.main([str(path), "--json", str(out)], builder=_builder()) == 3
    assert not out.exists()
    err = capsys.readouterr().err
    assert "stopped before analysis" in err and "sha256" in err


def test_an_unstable_rerun_is_listed_with_position_and_reason(tmp_path, monkeypatch, capsys):
    path = _artifact(tmp_path)
    ablated = ablation.ablated_planner(w)            # built from the live planner first
    live = w._select_display_plan
    calls = {"n": 0}

    def flaky(*args, **kwargs):                      # first call as shipped, later calls differ
        calls["n"] += 1
        plan = live(*args, **kwargs)
        return plan if calls["n"] == 1 else (0, len(args[0]) - 1)
    monkeypatch.setattr(w, "_select_display_plan", flaky)
    result = ablation.analyse_sentence(_sentence(path), _builder(), ablated, w)
    assert result["status"] == "harness_mismatch" and "different plan" in result["reason"]
    assert result["recorded_plan"] != result["rerun_plan"]


def test_main_lists_unstable_sentences_with_their_position(tmp_path, monkeypatch, capsys):
    path = _artifact(tmp_path)
    monkeypatch.setattr(ablation, "analyse_sentence", lambda *a, **k: {
        "status": "harness_mismatch", "reason": "rerun differed",
        "recorded_plan": [0, 5, 43], "rerun_plan": [0, 43]})
    out = tmp_path / "o.json"
    ablation.main([str(path), "--json", str(out)], builder=_builder())
    data = json.loads(out.read_text(encoding="utf-8"))[0]
    assert data["counts"]["harness_mismatch"] == 1
    assert data["harness_mismatch"][0]["segment_position"] == 0
    assert data["harness_mismatch"][0]["text"] == TEXT
    assert "NOT INTERPRETED segment 0" in capsys.readouterr().out


def test_main_reports_counts_and_writes_json_without_touching_inputs(tmp_path, capsys):
    path = _artifact(tmp_path)
    before = path.read_bytes()
    out = tmp_path / "o.json"
    assert ablation.main([str(path), "--json", str(out)], builder=_builder()) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data[0]["counts"]["changed"] == 1 and data[0]["counts"]["sentences"] == 1
    assert data[0]["planner_source_sha256"] == probe.planner_source_sha256(w)
    assert path.read_bytes() == before
    assert "harness_mismatch" in capsys.readouterr().out


def test_json_may_not_overwrite_an_input(tmp_path):
    path = _artifact(tmp_path)
    with pytest.raises(SystemExit) as raised:
        ablation.main([str(path), "--json", str(path)], builder=_builder())
    assert raised.value.code == 2
