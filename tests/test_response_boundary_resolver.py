"""Production opt-in, surface preservation, and cache isolation."""
from dataclasses import replace
from io import StringIO
from pathlib import Path

import pytest

from jp_learning_platform import __main__ as cli
from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import (
    JapaneseSentenceBoundaryResolver,
    SudachiMorphologicalAnalyzer,
)
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload, _segment_payload
from jp_learning_platform.infrastructure.response_boundary_resolver import (
    ResponseBoundaryResolver,
    _refine,
)
from jp_learning_platform.workflow import SentenceBoundaryResolution, SentenceBoundaryResolutionRequest
from jp_learning_platform.workflow.subtitle_pipeline_runner import _cumulative_stage_fingerprints


@pytest.fixture(scope="module")
def analyzer():
    return SudachiMorphologicalAnalyzer()


def sentence(text, *, start=0, boundaries=()):
    words = tuple(
        Word(c, TimeRange(start + i / 10, start + (i + 1) / 10))
        for i, c in enumerate("".join(text.split()))
    )
    return Sentence(text, TimeRange(start, words[-1].time_range.end_seconds),
                    words, asr_boundary_word_indexes=boundaries)


def resolution(*sentences):
    segment = Segment(0, "".join(s.text for s in sentences),
                      TimeRange(sentences[0].time_range.start_seconds, sentences[-1].time_range.end_seconds),
                      sentences)
    return SentenceBoundaryResolution(Path("sample.mp3"), (segment,))


@pytest.mark.parametrize("left,right,reason", [
    ("そうだね", "出発しよう", "volitional"),
    ("楽しいね", "また遊ぼう", "volitional"),
    ("そうですね", "そうしましょう", "volitional"),
    ("そうですか", "ありがとうございます", "polite_reply"),
    ("いいね", "そうしよう", "volitional"),
    ("そうだね", "なっちが見てから3人で話そう", "volitional"),
    ("重いぞ", "どうしよう", "volitional"),
    ("そうですか", "おめでとうございます", "polite_reply"),
    ("ああそうですね", "重複する部分は削除しましょう", "volitional"),
])
def test_grammar_without_reference(analyzer, left, right, reason):
    original = resolution(sentence(left + right))
    result = _refine(original, analyzer)
    assert [s.text for s in result.segments[0].sentences] == [left, right]
    assert result.decisions[0].reason == "response_before_" + reason
    assert _refine(result, analyzer) is result


@pytest.mark.parametrize("text", [
    "そうだそれを書こう", "そうですか小さかった頃に家に通ってきた子がいる",
    "そうだね明日は晴れるだろう", "そうだね明日行こうと思う",
    "そうだね「また遊ぼう」", "そうだね、出発しよう", "そうだね出発しようって言おう",
    "資料を確認してくれる担当者には頼んでおこう", "はいそして戻ります",
    "すみません雑誌に載せる写真をお願いしたいんですが",
    "あそこに置いた荷物を持ってきて", "あの人は誰ですか",
])
def test_uncertain_or_embedded_stays_intact(analyzer, text):
    before = resolution(sentence(text))
    assert _refine(before, analyzer) is before


@pytest.mark.parametrize("text", [
    "いいねボタンを押しましょう",
    "いいね数を見てみよう",
    "いいねボタンをクリックしよう",
    "そうですかどうか確認しましょう",
])
def test_ambiguous_prefix_preserves_full_resolution(tmp_path, analyzer, text):
    original = resolution(sentence(text))
    assert _refine(original, analyzer) is original
    req = SentenceBoundaryResolutionRequest(
        tmp_path / "sample.mp3", tmp_path, "test", original.segments
    )
    baseline = JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer).resolve(req)
    assert [s.text for g in baseline.segments for s in g.sentences] == [text]
    assert ResponseBoundaryResolver(morphological_analyzer=analyzer).resolve(req) == baseline


def test_ambiguous_noun_start_and_missing_words_stay_intact(analyzer):
    label = sentence("楽しいねボタンを押そう", boundaries=(4,))
    missing = replace(sentence("そうだね出発しよう", start=3), words=())
    target = sentence("いいねそうしよう", start=6)
    out = _refine(resolution(label, missing, target), analyzer)
    first, second, left, right = out.segments[0].sentences
    assert first is label and second is missing
    assert (left.text, right.text) == ("いいね", "そうしよう")
    assert _refine(out, analyzer) is out


def test_asr_word_coordinates_preserve_original_text_and_neighbors(analyzer):
    prior = replace(sentence("どうする"), is_question=True)
    target = sentence("はい そして戻ります", start=1, boundaries=(1, 2, 6))
    after = sentence("また後で", start=4)
    before = resolution(prior, target, after)
    out = _refine(before, analyzer)
    group, = out.segments
    first, left, right, last = group.sentences
    assert first is prior and last is after
    assert (left.text, right.text) == ("はい", "そして戻ります")
    assert group.text == before.segments[0].text
    assert group.time_range == before.segments[0].time_range
    assert left.words + right.words == target.words
    assert left.asr_boundary_word_indexes == (1,)
    assert right.asr_boundary_word_indexes == (4,)
    d, = out.decisions
    assert (d.sentence_index, d.word_index, d.gap_seconds) == (1, 1, 0)
    assert _segment_from_payload(_segment_payload(group)) == group


def test_whitespace_and_explicit_asr_are_independent_evidence(analyzer):
    for s in (sentence("はい そして戻ります"), sentence("はいそして戻ります", boundaries=(2,))):
        result = _refine(resolution(s), analyzer)
        assert len(result.decisions) == 1
        assert result.decisions[0].reason == "response_before_conjunction"


def test_only_children_reclassified(analyzer):
    s = sentence("そうですかありがとうございます")
    q, answer = _refine(resolution(s), analyzer).segments[0].sentences
    assert q.is_question and not answer.is_question


def test_alignment_guards(analyzer):
    s = sentence("そうだね出発しよう")
    w = s.words
    together = Word("ね出", TimeRange(.3, .5))
    for candidate in (
        replace(s, text="そうだね帰ろう"),
        replace(s, words=(*w[:3], together, *w[5:])),
        replace(s, words=(*w[:3], Word("ね", TimeRange(.3, .41)), *w[4:])),
        replace(s, words=(*w[:3], Word("ね", TimeRange(.3, .3)), *w[4:])),
        replace(s, anomaly_kinds=("suspect",)),
        replace(s, learning_words_suppressed=True),
        replace(s, excluded_from_language_evaluation=True),
        replace(s, time_range=TimeRange(0, 10)),
    ):
        obj = resolution(candidate)
        assert _refine(obj, analyzer) is obj


def test_full_resolver_runs_original_then_refinement(tmp_path, analyzer):
    s = sentence("そうだねやってみよう")
    req = SentenceBoundaryResolutionRequest(
        tmp_path / "sample.mp3", tmp_path, "test", resolution(s).segments
    )
    a = JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer).resolve(req)
    b = ResponseBoundaryResolver(morphological_analyzer=analyzer).resolve(req)
    assert b == _refine(a, analyzer)
    assert [v.text for g in b.segments for v in g.sentences] == ["そうだね", "やってみよう"]
    assert b.decisions[-1].reason == "response_before_volitional"


def test_cli_and_cache(monkeypatch):
    class Captured(Exception):
        pass

    runners = []
    def capture(**kw):
        runners.append(original(**kw))
        raise Captured

    original = cli.SubtitlePipelineRunner
    monkeypatch.setattr(cli, "SubtitlePipelineRunner", capture)
    for args in ([], ["--enable-response-boundaries"]):
        with pytest.raises(Captured):
            cli.main(["transcribe", "input", *args])
    a, b = runners
    assert type(a.sentence_boundary_resolver) is JapaneseSentenceBoundaryResolver
    assert type(b.sentence_boundary_resolver) is ResponseBoundaryResolver

    def keys(runner):
        return _cumulative_stage_fingerprints(
            runner.cache_namespace, runner._stages(), audio_normalizer=runner.audio_normalizer
        )
    i = next(i for i, s in enumerate(a._stages()) if getattr(s, "resolver", None) is a.sentence_boundary_resolver)
    ka, kb = keys(a), keys(b)
    assert i > 0 and ka[:i] == kb[:i]
    assert len(ka) == len(kb) and all(x != y for x, y in zip(ka[i:], kb[i:]))


def test_cli_explains_missing_analysis():
    err = StringIO()
    assert cli.main(["transcribe", "input", "--disable-word-normalization",
                     "--enable-response-boundaries"], stderr=err) == 1
    assert "requires morphological analysis" in err.getvalue()


@pytest.mark.parametrize("text,parts", [
    ("そうだそれを書こう", ("そうだ", "それを書こう")),
    ("そうですこれを使いましょう", ("そうです", "これを使いましょう")),
])
def test_proposal_needs_a_recent_question_across_segments(analyzer, text, parts):
    prior = replace(sentence("何がいいですか"), is_question=True)
    target = sentence(text, start=1)
    first, = resolution(prior).segments
    second = replace(resolution(target).segments[0], position=1)
    original = SentenceBoundaryResolution(Path("sample.mp3"), (first, second))
    out = _refine(original, analyzer)
    assert out.segments[0] is first
    assert tuple(s.text for s in out.segments[1].sentences) == parts
    assert out.decisions[-1].reason == "response_after_question_before_proposal"
    assert _refine(out, analyzer) is out
    for other in (
        replace(prior, is_question=False), replace(prior, words=()),
        replace(prior, excluded_from_language_evaluation=True),
        replace(prior, anomaly_kinds=("suspect",)),
    ):
        before = resolution(other, target)
        assert _refine(before, analyzer) is before
    for start in (0.5, 10):
        before = resolution(prior, sentence(text, start=start))
        assert _refine(before, analyzer) is before


@pytest.mark.parametrize("text", [
    "そうだそれを書こうと思う", "そうだそれを書くだろう", "そうだったらこれを使おう",
    "そうだそれが欲しい", "そうだ資料を書こう", "そうだそれを書こう、次に進もう",
])
def test_question_alone_does_not_license_a_split(analyzer, text):
    prior = replace(sentence("何がいいですか"), is_question=True)
    before = resolution(prior, sentence(text, start=1))
    assert _refine(before, analyzer) is before


@pytest.mark.parametrize("left,right", [
    ("そうですか", "小さかった頃に通った店が閉まったんです"),
    ("そうですね", "遠い国から届いた手紙を読みました"),
    ("そうですか", "寒い日に走った人が優勝したと聞きました"),
])
def test_modifier_requires_explicit_asr_and_preserves_word_offsets(analyzer, left, right):
    for text in (left + right, left + " " + right):
        before = resolution(sentence(text))
        assert _refine(before, analyzer) is before
    k = len(left)
    s = sentence(left + right, boundaries=(k, k + 3))
    out = _refine(resolution(s), analyzer)
    l, r = out.segments[0].sentences
    assert (l.text, r.text) == (left, right)
    assert l.words + r.words == s.words and r.asr_boundary_word_indexes == (3,)
    assert out.decisions[-1].reason == "response_before_asr_modifier"
    assert _refine(out, analyzer) is out


@pytest.mark.parametrize("right", [
    "どうか確認しましょう", "近い駅で本を買いました", "寒い日に走った人が優勝しましたか",
    "寒い日に走った人が、次の大会で優勝しました", "寒い日に走った人がと聞きました",
    "「寒い日に走った人が優勝しました」", "寒い日に走った人が優勝したか確認します",
])
def test_asr_hint_cannot_override_ambiguity(analyzer, right):
    before = resolution(sentence("そうですか" + right, boundaries=(5,)))
    assert _refine(before, analyzer) is before


@pytest.mark.parametrize("left,right", [
    ("いいね", "高い丘から走る車を見よう、また行こう"),
    ("美しいね", "長い橋から見える山を撮りたいね"),
])
def test_invitation_can_support_an_evaluation_before_a_new_clause(analyzer, left, right):
    target = sentence(left + right, start=1)
    for s in (resolution(target), resolution(sentence("先に行ったよ"), target)):
        assert _refine(s, analyzer) is s
    prior = sentence("一緒に行こうよ")
    following = sentence("わかった", start=6)
    out = _refine(resolution(prior, target, following), analyzer)
    a, l, r, b = out.segments[0].sentences
    assert a is prior and b is following
    assert (l.text, r.text) == (left, right)
    assert l.words + r.words == target.words
    assert out.decisions[-1].reason == "response_after_invitation_before_modifier"
    assert _refine(out, analyzer) is out


@pytest.mark.parametrize("left,right", [
    ("雨が降った", "でも私は行かない"),
    ("先生が来ました", "しかし彼は帰りました"),
    ("ああそれ友達がやってた", "でも私は送り返すのも面倒だなと思って"),
])
def test_past_clause_then_contrast_topic(analyzer, left, right):
    before = sentence("どうする")
    target = sentence(left + right, start=1)
    after = sentence("また明日", start=6)
    out = _refine(resolution(before, target, after), analyzer)
    prior, l, r, following = out.segments[0].sentences
    assert prior is before and following is after
    assert (l.text, r.text) == (left, right)
    assert l.words + r.words == target.words
    assert out.decisions[-1].reason == "past_clause_before_contrast_topic"
    assert _refine(out, analyzer) is out


@pytest.mark.parametrize("text", [
    "僕が読んでも私は分からない", "雨が降っても私は出かけます",
    "兄が来たらでも私は困ります", "兄が買った本でも私は読まない",
    "兄が出かけたでも私は", "兄が出かけたでも私は仕事をして",
    "兄が出かけたでも私は帰るって言った", "兄が出かけた「でも私は帰ります」",
    "妹が帰ったでも弟も帰りました", "帰ったでも私は行きます",
    "雪が降ったでも私は家にいたでも彼は出かけた",
])
def test_attached_ambiguous_or_quoted_contrast_is_unchanged(analyzer, text):
    before = resolution(sentence(text))
    assert _refine(before, analyzer) is before


@pytest.mark.parametrize("left,right", [
    ("野菜が安く買えるの", "赤いトマトって味が濃いね"),
    ("海が青く見えるの", "赤い花って色が濃いね"),
    ("今はフリーマーケットとかで昔のものが安く買えるの", "古い着物って今のと違って個性的な柄も多いし"),
])
def test_explanation_requires_explicit_asr_and_new_topic(analyzer, left, right):
    k = len(left)
    for s in (sentence(left + right), sentence(left + " " + right),
              sentence(left + right, boundaries=(k - 1,))):
        original = resolution(s)
        assert _refine(original, analyzer) is original
    target = sentence(left + right, boundaries=(2, k, k + 3))
    out = _refine(resolution(target), analyzer)
    l, r = out.segments[0].sentences
    assert (l.text, r.text) == (left, right)
    assert l.words + r.words == target.words
    assert (l.asr_boundary_word_indexes, r.asr_boundary_word_indexes) == ((2,), (3,))
    assert out.decisions[-1].reason == "explanation_before_asr_topic"
    assert _refine(out, analyzer) is out


@pytest.mark.parametrize("left,right", [
    ("私が選んだの", "赤い靴って値段も安いね"),
    ("僕が持っているの", "古い本って表紙が赤いね"),
    ("野菜が安く買えるの", "で毎日通っています"),
    ("野菜が安く買えるの", "赤いトマトって言ったよ"),
    ("野菜が安く買えるの", "赤いトマトって味が濃いと思う"),
    ("野菜が安く買えるの", "赤いトマトの値段が安いね"),
    ("野菜が安く買えるの", "赤いトマトって値段が"),
])
def test_nominalization_and_incomplete_topics_remain_intact(analyzer, left, right):
    before = resolution(sentence(left + right, boundaries=(len(left),)))
    assert _refine(before, analyzer) is before


def test_contrast_cannot_split_within_an_asr_word(analyzer):
    s = sentence("雨が降ったでも私は行かない")
    w = s.words
    fused = Word("たで", TimeRange(.4, .6))
    original = resolution(replace(s, words=(*w[:4], fused, *w[6:])))
    assert _refine(original, analyzer) is original
