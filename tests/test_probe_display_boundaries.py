"""The display-boundary probe reports what the real builder computed, and changes nothing."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "experiments"))

import probe_display_boundaries as probe  # noqa: E402
from jp_learning_platform.infrastructure import word_subtitle_builder as w  # noqa: E402
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder  # noqa: E402

SHORT = "そうですねスムーズにご案内できるように空いた席のお皿は早く下げるようにします"
LONG = SHORT + "それからお客様にはメニューをお渡ししてお待ちいただくようにお願いします"


@pytest.fixture(autouse=True)
def _no_real_sudachi(monkeypatch):
    # The builder's conjunction scan builds its own Sudachi analyzer; keep the
    # plumbing tests independent of the dictionary.
    monkeypatch.setattr(w, "_independent_conjunction_spans", lambda text: ())


class _NoMorphemes:
    def analyze(self, text):
        return ()


class _NoDependencies:
    def analyze_dependencies(self, text):
        return ()


def _builder():
    return WordSubtitleBuilder(analyzer=_NoMorphemes(), syntax_analyzer=_NoDependencies())


def _artifact(tmp_path, text=SHORT, name="a.json"):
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


def _report(tmp_path, text=SHORT, *extra):
    path = _artifact(tmp_path, text)
    out = tmp_path / "r.json"
    assert probe.main([str(path), "--contains", "そうですね", "--json", str(out), *extra],
                      builder=_builder(), syntax=_NoDependencies()) == 0
    return path, json.loads(out.read_text(encoding="utf-8"))[0]


def test_probe_reports_the_cues_the_builder_produces(tmp_path):
    path, report = _report(tmp_path)
    sentence = next(probe._load_sentences(path))[2]
    expected = [c[0] for c in _builder()._display_cues(sentence)]
    assert [c["text"] for c in report["cues"]] == expected
    assert "".join(expected) == sentence.text
    assert len([b for b in report["boundaries"] if b["chosen_cut"]]) == len(expected) - 1


def test_safe_column_is_what_the_builders_own_safety_filter_returned(tmp_path, monkeypatch):
    """A protection added to the safety filter must show up; the probe never re-derives it."""
    original = w._safe_display_boundary_indexes
    calls = []

    def protective(sentence, boundaries, analyzer, *extra, **kwargs):
        # Stand-in for modifier-structure protection that only the builder's own
        # call sees (it has context the probe lacks): the first call forbids cuts
        # 5 and 10; any later call, such as a probe re-deriving it, would not.
        calls.append(1)
        full = original(sentence, boundaries, analyzer)
        return tuple(i for i in full if i not in (5, 10)) if len(calls) == 1 else full
    monkeypatch.setattr(w, "_safe_display_boundary_indexes", protective)
    _, report = _report(tmp_path, LONG)
    safe = {b["index"]: b["safe"] for b in report["boundaries"]}
    assert safe[5] is False and safe[10] is False and safe[11] is True
    assert report["boundaries"][5]["chosen_cut"] is False
    assert w._safe_display_boundary_indexes is protective  # restored to the patched value


def test_short_sentence_candidate_filter_is_visible_in_the_plan_candidates(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "_display_boundary_priorities",
                        lambda sentence, boundaries, syntax, max_chars=42: {5: 30., 10: 1.})
    _, report = _report(tmp_path, SHORT + "ます")
    rows = {b["index"]: b for b in report["boundaries"]}
    assert rows[5]["safe"] and rows[10]["safe"]            # both safe in isolation
    assert rows[5]["candidate_for_plan"] is True            # strong cut kept for the plan
    assert rows[10]["candidate_for_plan"] is False          # weak cut filtered out
    assert rows[5]["priority"] == 30.0


def test_plan_priority_shows_the_asr_tie_breaker_separately(tmp_path):
    path = _artifact(tmp_path, LONG)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["context"]["document"]["segments"][0]["sentences"][0]["asr_boundary_word_indexes"] = [10]
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "r.json"
    probe.main([str(path), "--contains", "そうですね", "--json", str(out)],
               builder=_builder(), syntax=_NoDependencies())
    row = json.loads(out.read_text(encoding="utf-8"))[0]["boundaries"][10]
    assert row["plan_priority"] is not None and "priority" in row


def test_dependency_tokens_are_labelled_as_an_extra_parse(tmp_path):
    _, report = _report(tmp_path)
    assert "tokens_extra_parse" in report and "tokens" not in report


def test_hooks_are_removed_after_the_probe(tmp_path):
    before = {name: getattr(w, name) for name in probe._HOOKED}
    _report(tmp_path)
    assert {name: getattr(w, name) for name in probe._HOOKED} == before


def test_probe_selects_by_text_and_returns_nonzero_when_nothing_matches(tmp_path):
    path = _artifact(tmp_path)
    assert probe.main([str(path), "--contains", "存在しない"], builder=_builder(),
                      syntax=_NoDependencies()) == 1


def test_probe_does_not_modify_the_artifact(tmp_path):
    path = _artifact(tmp_path)
    before = path.read_bytes()
    probe.main([str(path), "--contains", "そうですね"], builder=_builder(), syntax=_NoDependencies())
    assert path.read_bytes() == before


def test_json_output_may_not_overwrite_the_input_even_through_an_alias(tmp_path):
    path = _artifact(tmp_path)
    before = path.read_bytes()
    link = tmp_path / "alias.json"
    os.symlink(path, link)
    hard = tmp_path / "hard.json"
    os.link(path, hard)
    for target in (path, link, hard, tmp_path / "." / "a.json"):
        with pytest.raises(SystemExit) as raised:
            probe.main([str(path), "--contains", "そうですね", "--json", str(target)],
                       builder=_builder(), syntax=_NoDependencies())
        assert raised.value.code == 2
    assert path.read_bytes() == before


def test_missing_helper_is_reported_before_anything_is_replaced(tmp_path, monkeypatch):
    before = {name: getattr(w, name) for name in probe._HOOKED}
    monkeypatch.delattr(w, probe._HOOKED[-1])
    path = _artifact(tmp_path)
    with pytest.raises(RuntimeError, match=probe._HOOKED[-1]):
        probe.main([str(path), "--contains", "そうですね"], builder=_builder(),
                   syntax=_NoDependencies())
    for name in probe._HOOKED[:-1]:
        assert getattr(w, name) is before[name]


def test_failure_while_installing_hooks_restores_the_ones_already_installed():
    class Module:
        a = staticmethod(lambda: "a")
        b = staticmethod(lambda: "b")
        c = staticmethod(lambda: "c")

        def __setattr__(self, name, value):
            if name == "c":
                raise AttributeError("cannot patch c")
            object.__setattr__(self, name, value)

    module = Module()
    originals = {n: getattr(module, n) for n in "abc"}
    probe_hooked = probe._HOOKED
    probe._HOOKED = ("a", "b", "c")
    try:
        with pytest.raises(AttributeError, match="cannot patch c"):
            with probe._recording(module, {}):
                pass
    finally:
        probe._HOOKED = probe_hooked
    assert {n: getattr(module, n) for n in "abc"} == originals


def test_exception_inside_the_builder_still_restores_the_hooks(tmp_path, monkeypatch):
    before = {name: getattr(w, name) for name in probe._HOOKED}

    def boom(*args, **kwargs):
        raise ValueError("builder failure")
    monkeypatch.setattr(w, "_complete_clause_boundary_indexes", boom)
    before["_complete_clause_boundary_indexes"] = boom
    path = _artifact(tmp_path, LONG)
    with pytest.raises(ValueError, match="builder failure"):
        probe.main([str(path), "--contains", "そうですね"], builder=_builder(),
                   syntax=_NoDependencies())
    assert {name: getattr(w, name) for name in probe._HOOKED} == before
