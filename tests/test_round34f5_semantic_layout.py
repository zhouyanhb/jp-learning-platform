"""A reading target cannot supply missing evidence for a linguistic cut."""
import pytest

from jp_learning_platform.domain import LearningWord, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import word_subtitle_builder as builder
from jp_learning_platform.infrastructure.pipeline_config import SubtitleDisplayConfig


def sentence_for(parts, spans):
    words, units = [], []
    offset = 0
    for i, (part, span) in enumerate(zip(parts, spans, strict=True)):
        words.append(Word(part, TimeRange(*span)))
        units.append(LearningWord(part, offset, offset + len(part), (i,), words[-1].time_range))
        offset += len(part)
    return Sentence("".join(parts), TimeRange(spans[0][0], spans[-1][1]),
                    tuple(words), learning_words=tuple(units),
                    asr_boundary_word_indexes=tuple(range(1, len(parts))))


@pytest.mark.parametrize("chars,seconds", [(6, 10), (42, 3), (4, 2), (42, 10)])
@pytest.mark.parametrize("parts", [
    ("新たな世界を", "見てみたいと思います"),
    ("資料確認事項", "次へ"),
    ("その施設で行える", "新しい活動を紹介します"),
    ("子供たちが笑顔で駆け寄って", "きてくれるので助かります"),
    ("機械を止めないと", "いけないんです"),
])
def test_weak_edges_stay_joined_even_with_a_pause_and_asr_edge(parts, chars, seconds):
    s = sentence_for(parts, [(0., 5.), (8., 14.)])
    cues = builder.WordSubtitleBuilder(SubtitleDisplayConfig(chars, seconds))._display_cues(s)
    assert cues == ((s.text, s.time_range, 0, len(s.text)),)


def test_independent_sentences_can_split_and_one_side_can_exceed_both_targets():
    pieces = ("資料を確認しました。", "次の作業について皆さんに詳しく説明します。")
    s = sentence_for(pieces, [(0, 3), (3, 16)])
    cues = builder.WordSubtitleBuilder(SubtitleDisplayConfig(12, 8))._display_cues(s)
    assert [t for t, *_ in cues] == list(pieces)
    assert [cue[1] for cue in cues] == [TimeRange(0, 3), TimeRange(3, 16)]
    assert cues[0][3] == cues[1][2] == len(pieces[0])


def test_full_sentence_competes_despite_positive_but_weak_layout_preference():
    plan = builder._select_display_plan(((0, 0.), (1, .1), (43, 9.)), {1: 1.}, (0, 1, 2), 42, 10)
    assert plan == (0, 2)


def test_no_zero_duration_or_duplicate_edge_on_overlapping_boundaries():
    plan = builder._select_display_plan(((0, 0.), (6, 0.), (55, 13.)), {1: 24.}, (0, 1, 2), 42, 10)
    assert plan == (0, 2)
