"""Grammatical integrity on development data, not an acoustic-boundary test."""
import json
from pathlib import Path

import pytest

pytest.importorskip('sudachipy')
pytest.importorskip('ja_ginza')

from jp_learning_platform.domain import Document, PipelineContext, Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest
from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
from experiments.replay_turn_dataset import build_stages


@pytest.fixture(scope='module')
def analyzer():
    return SudachiMorphologicalAnalyzer()


def _request(text, boundary, pause=.3):
    words=[]
    time=0.
    for i,char in enumerate(text):
        if i==boundary:
            time+=pause
        words.append(Word(char,TimeRange(time,time+.06)))
        time+=.06
    sentence=Sentence(text,TimeRange(0,time),tuple(words))
    segment=Segment(0,text,sentence.time_range,(sentence,))
    return SentenceBoundaryResolutionRequest(Path('recorded.mp3'),Path('work'),'grammar-test',(segment,))


def test_recorded_conjecture_survives_downstream_and_preserves_words(tmp_path,analyzer):
    fixture=Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2010_07_conjectural_continuation.json'
    case=json.loads(fixture.read_text())
    segment=_segment_from_payload(case['segment'])
    original=tuple((w.text,w.time_range,w.confidence) for s in segment.sentences for w in s.words)
    context=PipelineContext('grammar-replay',Document(Path('recorded.mp3'),(segment,)),tmp_path)
    for stage in build_stages(analyzer,tmp_path):
        context=stage.run(context).context
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    final=json.loads((tmp_path/'recorded.json').read_text())
    sentences=[s for g in final['segments'] for s in g['sentences']]
    assert len(sentences)==1
    assert sentences[0]['text']==segment.text
    assert not sentences[0]['is_question']
    assert len(final['subtitles'])==1
    cue=final['subtitles'][0]
    assert cue['text']==segment.text
    assert cue['start_char']==0 and cue['end_char']==len(segment.text)
    assert cue['start_seconds']==segment.time_range.start_seconds
    assert cue['end_seconds']==segment.time_range.end_seconds
    assert case['required_continuation'] in (tmp_path/'recorded.srt').read_text()
    after=tuple((w.text,w.time_range,w.confidence) for g in context.document.segments for s in g.sentences for w in s.words)
    assert after==original


@pytest.mark.parametrize('text',[
    '今日は雨になるかもしれないね',
    '明日は来るかもしれません',
    'この方法がいいかも知れない',
    'これは可能かもしれませんでした',
    '雨が降ったかもしれない',
    '前の案がよかったかもしれません',
    '明日は来るかもしれぬ',
])
def test_conjectural_chain_is_not_split_at_question_particle(text,analyzer):
    boundary=text.index('かも')+1
    result=JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer).resolve(_request(text,boundary))
    assert not any(d.word_index==boundary-1 for d in result.decisions)
    assert any('かも' in s.text for g in result.segments for s in g.sentences)


@pytest.mark.parametrize('left,right',[
    ('終わりましたか','もしよければ教えてください'),
    ('行きますか','もしくは家にいますか'),
    ('終わったか','もし終わったなら教えてください'),
])
def test_real_question_and_following_conditional_or_alternative_stay_separate(left,right,analyzer):
    result=JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer).resolve(_request(left+right,len(left),.6))
    assert any(d.word_index==len(left)-1 for d in result.decisions)
    assert any(s.text==left and s.is_question for g in result.segments for s in g.sentences)


def test_explicit_question_punctuation_is_still_authoritative(analyzer):
    left = '終わりましたか。'
    right = 'もしよければ教えてください'
    result = JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer).resolve(
        _request(left + right, len(left), .3)
    )
    assert any(d.word_index == len(left) - 1 and d.reason == 'terminal_mark'
               for d in result.decisions)
    # The baseline can retain a standalone punctuation token as its own piece;
    # this guard must not erase the explicit boundary or join the two clauses.
    assert not any('終わりました' in s.text and 'もし' in s.text
                   for g in result.segments for s in g.sentences)
