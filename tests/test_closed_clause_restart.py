from pathlib import Path
import pytest
from jp_learning_platform.domain import Word,Sentence,Segment,TimeRange
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest


def resolve_text(text):
    words=tuple(Word(c,TimeRange(i*.05,(i+1)*.05)) for i,c in enumerate(text))
    sentence=Sentence(text,TimeRange(0,len(text)*.05),words)
    segment=Segment(0,text,sentence.time_range,(sentence,))
    return JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
        SentenceBoundaryResolutionRequest(Path('audio.mp3'),Path('.'),'restart-regression',(segment,)))


def cuts(result):
    parts=[s.text for seg in result.segments for s in seg.sentences]
    cursor=0; offsets=[]
    for part in parts[:-1]:cursor+=len(part);offsets.append(cursor)
    return parts,offsets


@pytest.mark.parametrize('left,right',[
 ('アルバイトの皆さんお疲れ様です','本日の市民野球大会を無事終えることができました'),
 ('もうあんまり腫れてはいませんね','杖を使わなくてもいいですよ'),
 pytest.param('今日は休みです','明日は出勤します',marks=pytest.mark.xfail(strict=True,reason='Known miss: joint parse has one root; do not force an uncertain split.')),
 pytest.param('作業は終わりました','明日は点検します',marks=pytest.mark.xfail(strict=True,reason='Known miss: joint parse has one root; do not force an uncertain split.')),
 ('準備できましたね','次は資料を配ります'),
 pytest.param('こちらでいいですよね','明日は受付に来てください',marks=pytest.mark.xfail(strict=True,reason='Known miss: joint parse has one root; do not force an uncertain split.')),
 ('作業は終わりました','次は資料を配ります'),
 ('皆さんお疲れ様です','次は資料を配ります'),
])
def test_closed_ending_and_independent_predicate_restart_without_pause(left,right):
    result=resolve_text(left+right);parts,offsets=cuts(result)
    assert ''.join(parts)==left+right
    assert len(left) in offsets


@pytest.mark.parametrize('left,right',[
 ('今日は休みです','から明日は出勤します'),
 ('大丈夫です','が確認が必要です'),
 ('いいですね','と彼が言いました'),
 ('お疲れ様です','という挨拶をしました'),
 ('元気ですね','という言葉が嬉しいです'),
 ('いいですよ','ね'),
 ('雨が降るか','どうか確認します'),
 ('発送してくれるか','分かりません'),
 ('腫れて','はいませんね'),
 ('2すみません','今日遅くなったんです'),
 ('書類を確認してくれる','人を探しています'),
])
def test_attached_or_embedded_continuation_is_not_cut(left,right):
    result=resolve_text(left+right);parts,offsets=cuts(result)
    assert ''.join(parts)==left+right
    assert len(left) not in offsets


def test_real_cases_stay_split_through_normalization_build_and_merge():
    import json
    from jp_learning_platform.domain import Document,PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger,LocalReadabilityOptimizer
    from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationStage
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow import SubtitleMergerStage,ReadabilityOptimizerStage
    fixture=json.loads((Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2025_07_closed_clause_restarts.json').read_text())
    for case in fixture['cases']:
        sentence=_sentence_from_payload(case['sentence'])
        segment=Segment(0,sentence.text,sentence.time_range,(sentence,))
        result=JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
            SentenceBoundaryResolutionRequest(Path('audio.mp3'),Path('.'),'real-regression',(segment,)))
        context=PipelineContext('real-regression',Document(Path('audio.mp3'),result.segments,()),Path('.'))
        for stage in [WordNormalizationStage(JapaneseLearningWordNormalizer()),SubtitleBuilderStage(WordSubtitleBuilder()),SubtitleDisplayNormalizationStage(),SubtitleMergerStage(ConservativeSubtitleMerger()),ReadabilityOptimizerStage(LocalReadabilityOptimizer())]:
            context=stage.run(context).context
        texts=[c.text.rstrip('。？?！!') for c in context.document.subtitles]
        for expected in case['expected_cues']:assert expected in texts


def test_closed_restart_helper_participates_in_cache_identity(monkeypatch):
    from jp_learning_platform.infrastructure import japanese_sentence_boundary_resolver as module
    resolver=JapaneseSentenceBoundaryResolver()
    identity=resolver.cache_fingerprint_identity()
    def disabled(left,right,analyzer):
        return False
    monkeypatch.setattr(module,'_closed_clause_restart',disabled)
    assert resolver.cache_fingerprint_identity()!=identity
