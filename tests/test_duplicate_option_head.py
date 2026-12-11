import json
from dataclasses import replace
from pathlib import Path

import pytest

from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
    _OwnedSentence, _remove_duplicate_option_label_heads,
)
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _context_from_payload


@pytest.mark.parametrize("case", ["recorded", "voiced", "no_sequence", "different_digit", "quantity"])
def test_drop_only_weak_echo_of_an_established_option(case):
    path = Path(__file__).parents[1] / "data/language_sentence_boundaries/n2_2025_07_duplicate_option_head.json"
    segments = _context_from_payload(json.loads(path.read_text())).document.segments
    entries = [_OwnedSentence(i, s) for i, g in enumerate(segments) for s in g.sentences]
    i = next(i for i, e in enumerate(entries) if e.sentence.text == "3")
    if case == "voiced":
        s = entries[i].sentence
        entries[i] = replace(entries[i], sentence=replace(s, words=(replace(s.words[0], confidence=.9),)))
    if case == "no_sequence":
        entries = entries[i:]
        i = 0
    if case in {"different_digit", "quantity"}:
        right = entries[i + 1]
        s = right.sentence
        if case == "different_digit":
            s = replace(s, text="4" + s.text[1:], words=(replace(s.words[0], text="4"), *s.words[1:]))
        else:
            s = replace(s, text="3冊の本を買った", words=(s.words[0], replace(s.words[1], text="冊の本を買った")),
                        asr_boundary_word_indexes=(), learning_words=())
        entries[i + 1] = replace(right, sentence=s)
        segments = tuple(replace(g, text=s.text) if j == right.owner else g for j, g in enumerate(segments))
    updated, decisions = _remove_duplicate_option_label_heads(entries, segments, SudachiMorphologicalAnalyzer())
    if case == "recorded":
        assert updated == entries[:i] + entries[i + 1:]
        assert [d.reason for d in decisions] == ["duplicate_option_label_head"]
    else:
        assert updated == entries
        assert not decisions
