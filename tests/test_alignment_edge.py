"""Boundary tests using real Japanese parsing and controlled alignment evidence."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from jp_learning_platform.infrastructure import whisperx_aligner as wx
from jp_learning_platform.infrastructure import alignment_edge as edge
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload


def segment(adapter, text, rows):
    return adapter._to_domain_segments(
        [
            dict(
                text=text,
                start=rows[0][1],
                end=rows[-1][2],
                words=[dict(word=t, start=s, end=e, score=c) for t, s, e, c in rows],
            )
        ]
    )[0]


def exercise(
    a="帰ります",
    frag="明日",
    b="の予定です",
    forward=True,
    gap=4,
    confidence=0.3,
    fault=None,
):
    pytest.importorskip("ja_ginza")
    import numpy as np

    adapter = wx.WhisperXAlignerAdapter("cpu", edge_retry=True)
    r = 2 + gap
    left = (a, 1, 1.75 if forward else 2, 0.98)
    right = (b, r if forward else r + 0.25, r + 2, 0.99)
    lo, hi = (1.75, 2) if forward else (r, r + 0.25)
    source = segment(adapter, a + frag + b, [left, (frag, lo, hi, confidence), right])
    groups = adapter._alignment_span_groups([source])
    lost = [
        (t, lo + i * (hi - lo) / len(frag), lo + (i + 1) * (hi - lo) / len(frag), 0)
        for i, t in enumerate(frag)
    ]
    rows = ([left] + lost, [right]) if forward else ([left], lost + [right])
    first = tuple(segment(adapter, s["text"], ws) for s, ws in zip(groups[0], rows))
    calls = []
    audio = np.ones(int((r + 3) * 16000), dtype=np.float32)
    if fault == "silence":
        audio.fill(0)

    def align(spans):
        calls.extend(spans)
        if fault == "exception":
            raise RuntimeError
        if fault == "empty":
            return ()
        start = r - 0.25 if forward else 2
        if fault == "overlap":
            start += 0.1
        if fault == "gap":
            start -= 0.1
        recovered = [
            (
                t,
                start + i * 0.25 / len(frag),
                start + (i + 1) * 0.25 / len(frag),
                0 if fault == "no gain" else 0.94,
            )
            for i, t in enumerate(frag)
        ]
        anchor = (b, r + 0.2, r + 2, 0.99) if fault == "drift" else right
        text = spans[0]["text"]
        if fault == "rewrite":
            text += "別"
        return (
            segment(
                adapter, text, recovered + [anchor] if forward else [left] + recovered
            ),
        )

    result = adapter._retry_split_words((source,), groups, first, align, audio=audio)
    assert len(calls) <= 1
    if result != first:
        assert calls and [s.text for s in result] == (
            [a, frag + b] if forward else [a + frag, b]
        )
        assert result[0].sentences[0].words[0] == first[0].sentences[0].words[0]
        assert result[1].sentences[0].words[-1] == first[1].sentences[0].words[-1]
    return result != first


@pytest.mark.parametrize(
    "a,frag,b,forward,gap,score",
    [
        ("帰ります", "明日", "の予定です", True, 2, 0.2),
        ("来週です", "新聞", "記者が集まった", True, 8, 0.8),
        ("終わりです", "自", "転車で通う", True, 3, 0.45),
        ("帰り", "ます", "明日の予定です", False, 6, 0.7),
        ("来週", "です", "新聞記者が集まった", False, 12, 0.05),
    ],
)
def test_general_recovery(a, frag, b, forward, gap, score):
    assert exercise(a, frag, b, forward, gap, score)


@pytest.mark.parametrize(
    "fault",
    ["exception", "empty", "rewrite", "silence", "no gain", "drift", "overlap", "gap"],
)
def test_reject_bad_retry(fault):
    assert not exercise(fault=fault)


def test_parser_failure():
    with patch.object(
        edge.GinzaDisplaySyntaxAnalyzer,
        "analyze_dependencies",
        side_effect=RuntimeError,
    ):
        assert not exercise()


@pytest.mark.parametrize(
    "args",
    [
        ("帰り", "ます", "明日の予定です", True, 20),
        ("帰ります", "明日", "の予定です", False, 4),
        ("終わりました", "学校", "へ行こう", True, 6),
        ("またね", "科学", "博物館は休みだ", True, 9),
        ("帰ります", "明日", "の予定です", True, 4, 0.99),
    ],
)
def test_intact_pause_low_edges_ambiguity_or_strong_asr(args):
    assert not exercise(*args)


def test_isolation():
    a = wx.WhisperXAlignerAdapter("cpu")
    assert not a.edge_retry
    assert (
        a.cache_fingerprint_identity()
        != wx.WhisperXAlignerAdapter(
            "cpu", edge_retry=True
        ).cache_fingerprint_identity()
    )


def test_archived_window_and_real_recovery():
    root = Path(__file__).parents[1]
    d = root / "output/jlpt-n2/.work/20261221_192144_948456/2025年12月N2听力"
    if not d.exists():
        pytest.skip("local archive required")

    def read(name):
        return tuple(
            map(
                _segment_from_payload,
                json.loads((d / name).read_text())["context"]["document"]["segments"],
            )
        )

    a = wx.WhisperXAlignerAdapter("cpu", edge_retry=True)
    spans = a._alignment_span_groups(read("01_whisper.json"))[27]
    assert [x["text"] for x in spans] == [
        "はいそれでお願いします女",
        "の人はこの後まず何をしますか 2",
        "番",
    ]
    assert read("02_align.json")[28].sentences[0].words[-1].confidence == 0
    p = root / "reports/round35a_alignment_boundary/candidate_results.json"
    if not p.exists():
        pytest.skip("run full audio verification first")
    data = json.loads(p.read_text())
    assert data["fp"] != data["default_fp"]
    left, right, _ = map(_segment_from_payload, data["sample"])
    assert left.text == "はいそれでお願いします"
    assert right.text == "女の人はこの後まず何をしますか 2"
    w = right.sentences[0].words[0]
    assert w.confidence > 0.5 and 153.7 < w.time_range.start_seconds < 153.8
    assert 154 < w.time_range.end_seconds < 154.15


def test_decoded_silence_can_dominate_high_scoring_path():
    np = pytest.importorskip("numpy")
    samples = np.zeros(16000, dtype=np.float32)
    samples[:3200] = 0.2
    assert not edge.has_signal(samples, wx.TimeRange(0, 1))
    assert edge.has_signal(samples, wx.TimeRange(0, 0.2))
    assert not edge.has_signal(None, wx.TimeRange(0, 1))


def test_real_alignment_from_cached_asr(tmp_path):
    import os

    if os.environ.get("RUN_LOCAL_ALIGNMENT") != "1":
        pytest.skip("requires local WhisperX weights and source audio")
    root = Path(__file__).parents[1]
    path = (
        root
        / "output/jlpt-n2/.work/20261221_192144_948456/2025年12月N2听力/01_whisper.json"
    )
    doc = json.loads(path.read_bytes())["context"]["document"]
    source = tuple(map(_segment_from_payload, doc["segments"][26:29]))
    adapter = wx.WhisperXAlignerAdapter("cpu", edge_retry=True)
    result = adapter.align(
        wx.WhisperXAlignmentRequest(
            root / doc["source_path"], tmp_path, "audio", source
        )
    )
    texts = [s.text for s in result.segments]
    i = texts.index("はいそれでお願いします")
    assert texts[i + 1] == "女の人はこの後まず何をしますか 2"
    word = result.segments[i + 1].sentences[0].words[0]
    assert word.text == "女" and word.confidence > 0.5
    assert abs(word.time_range.start_seconds - 153.73) < 0.04
    assert abs(word.time_range.end_seconds - 154.09) < 0.04
