"""Display cuts are independent of the resolver's linguistic sentence boundaries."""
import pytest

from jp_learning_platform.domain import LearningWord, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import word_subtitle_builder as builder
from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer


@pytest.fixture(scope="module")
def analyzers():
    return SudachiMorphologicalAnalyzer(), GinzaDisplaySyntaxAnalyzer()


def make_sentence(parts, *, asr=()):
    words = []
    units = []
    offset = 0
    for i, part in enumerate(parts):
        span = TimeRange(i * 0.4, (i + 1) * 0.4)
        words.append(Word(part.strip(), span))
        end = offset + len(part.strip())
        units.append(LearningWord(part.strip(), offset, end, (i,), span, True))
        offset = end
    return Sentence("".join(parts), TimeRange(0, len(parts) * 0.4),
                    words=tuple(words), learning_words=tuple(units),
                    asr_boundary_word_indexes=asr)


@pytest.mark.parametrize("space", ["", " "])
@pytest.mark.parametrize("left,right", [
    ("イベントで使う", "本2冊ピックアップしてくれる"),
    ("社会の変化に対応した教育が行える", "新校舎の建設を予定しております"),
    ("色が変化していく", "面白さがあります"),
    ("古くからある", "お菓子屋さんにお邪魔しています"),
    ("現状に不満や", "不足を感じている"),
    ("商品発表会で話すん", "だけど緊張のあまり食欲もないよ"),
    ("仕事を全部はできないの", "だから何をするか決める"),
    ("図書館で借りる", "本を読む"),
    ("駅前に建つ", "美術館を見学する"),
    ("机や", "椅子を運ぶ"),
    ("雪が降るの", "だから気をつけて"),
    ("明日行くん", "だけれど心配だ"),
])
def test_protected_link_is_not_a_display_cut(analyzers, left, right, space):
    morph, syntax = analyzers
    sentence = make_sentence([left + space, right], asr=(1,))
    tokens = syntax.analyze_dependencies(sentence.text)
    boundaries = builder._timed_boundaries(sentence)
    assert boundaries[1][0] == len(left + space)
    assert boundaries[1][0] in builder._bound_phrase_offsets(
        sentence.text, morph.analyze(left + right), tokens
    )
    safe = builder._safe_display_boundary_indexes(
        sentence, boundaries, morph, syntax_tokens=tokens
    )
    assert safe == (0, 2)


@pytest.mark.parametrize("left,right", [
    ("これは問題です。", "だから、もう一度説明します"),
    ("知らなかった", "もう一度ホームページ見てみる"),
    ("友達がやってた", "でも私は送ります"),
    ("今から行く", "明日は休みだ"),
    ("彼が帰るのだから", "私も帰る"),
    ("話すんだけど", "緊張する"),
])
def test_new_guard_leaves_other_boundaries_to_planner(analyzers, left, right):
    morph, syntax = analyzers
    text = left + right
    assert len(left) not in builder._bound_phrase_offsets(
        text, morph.analyze(text), syntax.analyze_dependencies(text)
    )


def test_no_positional_guess_on_misaligned_text(analyzers):
    morph, syntax = analyzers
    text = "図書館で借りる本を読む"
    assert not builder._bound_phrase_offsets(
        text, morph.analyze("別の文"), syntax.analyze_dependencies(text)
    )


def test_replan_entire_long_sentence_without_splitting_postposition(analyzers):
    morph, syntax = analyzers
    sentence = make_sentence([
        "本学園", "は", "再来年", "創立", "100周年", "を", "迎える", "に", "あたり ",
        "社会", "の", "変化", "に", "対応した", "教育", "が", "行える", "新校舎",
        "の", "建設", "を", "予定して", "おります",
    ], asr=(9,))
    cues = builder.WordSubtitleBuilder(analyzer=morph, syntax_analyzer=syntax)._display_cues(sentence)
    assert [cue[0].strip() for cue in cues] == [
        "本学園は再来年創立100周年を迎えるにあたり",
        "社会の変化に対応した教育が行える新校舎の建設を予定しております",
    ]
    assert "".join(cue[0] for cue in cues) == sentence.text
    assert cues[0][1].end_seconds == cues[1][1].start_seconds
    assert cues[0][3] == cues[1][2]
