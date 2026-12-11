"""Retiming chosen cue starts must not replan semantic cuts."""
from dataclasses import replace
from pathlib import Path
import json
import pytest

from jp_learning_platform.domain import Sentence, Segment, Subtitle, TimeRange, Word
from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
from jp_learning_platform.infrastructure.pipeline_cache import _context_from_payload
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder, _retime_selected_cue_starts
from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationRequest


def normalized(words, text='雨の音'):
    sentence = Sentence(text, TimeRange(0, 1.5), words)
    return JapaneseLearningWordNormalizer().normalize(WordNormalizationRequest(
        Path('audio.mp3'), (Segment(0, text, sentence.time_range, (sentence,)),))).segments


@pytest.mark.parametrize('onset,expected', [(.2,.2),(.8,.5)])
def test_existing_cut_preserved_while_source_gap_changes_only_playback_start(onset, expected):
    segments = normalized((Word('雨',TimeRange(0,.2),.9),Word('の',TimeRange(onset,1),.9),Word('音',TimeRange(1,1.5),.9)))
    cue = Subtitle(2,'の音',TimeRange(.2,1.5),source_sentence_index=0,start_char=1,end_char=3)
    result, = _retime_selected_cue_starts((cue,),segments)
    assert result.time_range.start_seconds == pytest.approx(expected)
    assert result.time_range.end_seconds == cue.time_range.end_seconds
    assert replace(result,time_range=cue.time_range) == cue


def test_punctuation_gap_uses_real_following_onset_without_replanning():
    segments=normalized((Word('雨、',TimeRange(0,.2),.9),Word('風',TimeRange(.8,1.5),.9)),'雨、風')
    cue=Subtitle(2,'風',TimeRange(.15,1.5),source_sentence_index=0,start_char=2,end_char=3)
    result, = _retime_selected_cue_starts((cue,),segments)
    assert result.time_range.start_seconds == pytest.approx(.45)
    assert result.time_range.end_seconds == 1.5


@pytest.mark.parametrize('mode', ['within_token','already_in_gap','mismatched_text','too_short'])
def test_uncertain_or_unnecessary_projection_is_not_applied(mode):
    words=(Word('雨',TimeRange(0,.2),.9),Word('の',TimeRange(.8,1),.9),Word('音',TimeRange(1,1.5),.9))
    segments=normalized(words)
    start,end=.2,1.5
    if mode=='within_token':segments=normalized((Word('雨の音',TimeRange(0,1.5),.9),))
    if mode=='already_in_gap':start=.6
    if mode=='mismatched_text':
        sen=segments[0].sentences[0]
        segments=(replace(segments[0],sentences=(replace(sen,words=(replace(sen.words[0],text='雪'),)+sen.words[1:]),)),)
    if mode=='too_short':end=.8
    cue=Subtitle(2,'の音',TimeRange(start,end),source_sentence_index=0,start_char=1,end_char=3)
    assert _retime_selected_cue_starts((cue,),segments)==(cue,)


def test_rejected_cut_migration_is_not_reintroduced_by_normalization_and_build():
    fixture=json.loads((Path(__file__).parents[1]/'data/subtitle_display_regressions/n2_2025_07_pause_plan_guard.json').read_text())
    sentence=fixture['sentence'];context=dict(run_id='regression',working_directory='.',document=dict(
        source_path='audio.mp3',subtitles=[],segments=[dict(position=0,text=sentence['text'],time_range=sentence['time_range'],sentences=[sentence])]))
    ctx=_context_from_payload(context)
    result=JapaneseLearningWordNormalizer().normalize(WordNormalizationRequest(ctx.document.source_path,ctx.document.segments))
    parts=WordSubtitleBuilder()._display_cues(result.segments[0].sentences[0])
    cuts=[p[3] for p in parts[:-1]]
    assert fixture['forbidden_cut_offset'] not in cuts
    assert cuts==[fixture['baseline_cut_offset']]


def test_build_projects_playback_start_after_keeping_the_selected_plan():
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuildRequest
    fixture=json.loads((Path(__file__).parents[1]/'data/subtitle_display_regressions/n2_2025_07_playback_gap.json').read_text())
    sentence=fixture['sentence']
    ctx=_context_from_payload(dict(run_id='regression',working_directory='.',document=dict(
        source_path='audio.mp3',subtitles=[],segments=[dict(position=0,text=sentence['text'],time_range=sentence['time_range'],sentences=[sentence])])))
    result=JapaneseLearningWordNormalizer().normalize(WordNormalizationRequest(ctx.document.source_path,ctx.document.segments))
    builder=WordSubtitleBuilder()
    plan=builder._display_cues(result.segments[0].sentences[0])
    built=builder.build(SubtitleBuildRequest(ctx.document.source_path,Path('.'),'regression',result.segments)).subtitles
    assert [p[3] for p in plan[:-1]]==[fixture['cut']]
    assert plan[1][1].start_seconds==pytest.approx(fixture['planned_start'])
    assert built[1].time_range.start_seconds==pytest.approx(fixture['listened_playback_start'])
    assert built[1].time_range.end_seconds==fixture['listened_end']
    assert [c.text for c in built]==[p[0] for p in plan]
    assert [c.time_range.end_seconds for c in built]==[p[1].end_seconds for p in plan]
