"""Detached nominal topic + adjunct + counterpart Nとpredicate."""
import json
from pathlib import Path
import pytest
from jp_learning_platform.domain import Document,PipelineContext
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _detached_comparative_topic
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from experiments.replay_turn_dataset import build_stages


def test_recorded_topic_and_short_conclusion_rebuild_through_pipeline(tmp_path):
    p=Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2025_07_detached_comparative_topic.json'
    segments=tuple(_segment_from_payload(s) for s in json.loads(p.read_text())['segments'])
    context=PipelineContext('detached-topic',Document(Path('recorded.mp3'),segments),tmp_path)
    words=tuple(w for g in segments for s in g.sentences for w in s.words)
    for stage in build_stages(SudachiMorphologicalAnalyzer(),tmp_path):context=stage.run(context).context
    sentences=[s for g in context.document.segments for s in g.sentences]
    assert len(sentences)==1
    assert [c.text for c in context.document.subtitles]==[
        'えーと入口のところの絵前回の打ち合わせで出口のところの絵と変えることにしたけど',
        '変えてよかったね',
    ]
    assert tuple(w for s in sentences for w in s.words)==words
    assert all(c.time_range.duration_seconds<=10 for c in context.document.subtitles)


@pytest.mark.parametrize('left,right,expected',[
 ('えーと入口のところの絵','前回の打ち合わせで出口のところの絵と変えることにしたけど変えてよかったね',True),
 ('玄関のマット','昨日の掃除で台所のマットと交換しました',True),
 ('私の趣味は旅行','昨日旅行に行きました',False),
 ('玄関のマット','はいきれいですね',False),
 ('玄関のマット','昨日の掃除で台所の床を拭きました',False),
])
def test_detached_topic_needs_a_matching_case_marked_counterpart(left,right,expected):
    a=SudachiMorphologicalAnalyzer()
    assert _detached_comparative_topic(left,right,a.analyze(left),a.analyze(right)) is expected
