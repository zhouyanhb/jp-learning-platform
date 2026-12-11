"""Discourse restart evidence must not absorb ordinary tense auxiliaries."""
import pytest
from jp_learning_platform.infrastructure.word_subtitle_builder import _independent_conjunction_spans


@pytest.mark.parametrize('text,right',[
    ('自信が持てなくて だから今回の実習で確かめたいです','だから'),
    ('資料を確認して ですから次の作業をお願いします','ですから'),
    ('作業が終わった だから明日は休みです','だから'),
])
def test_marked_or_finite_predicate_can_precede_copular_restart(text,right):
    start=text.index(right)
    assert (start,start+len(right)) in _independent_conjunction_spans(text)


@pytest.mark.parametrize('text',[
    '昨日はずっと本を読んで たから疲れました',
    'これは本 だから大切にしてください',
])
def test_spaced_auxiliary_or_nominal_complement_does_not_become_a_restart(text):
    assert _independent_conjunction_spans(text)==()


def test_no_forced_restart_without_a_supplied_phrase_onset():
    assert _independent_conjunction_spans('自信が持てなくてだから今回の実習で確かめたいです')==()


@pytest.mark.parametrize('text,recorded_spans', [
    ('私はこれが好きだ から選びました', ((9,11),)),
    ('資料を確認して から連絡します', ((7,10),(8,10))),
])
def test_preexisting_prefix_parse_false_positives_are_not_expanded(text, recorded_spans):
    # These were already false positives in the frozen pre-change helper.
    # This is a non-regression check, NOT a claim that they are normal or fixed.
    # Their lexical/prefix-parse limitation is recorded separately from the
    # copular-restart fix and must not be silently labelled a successful control.
    assert _independent_conjunction_spans(text) == recorded_spans


def test_recorded_restart_keeps_source_ranges_through_merge_and_exports(tmp_path):
    import json
    from pathlib import Path
    from jp_learning_platform.domain import Document, PipelineContext, Segment
    from test_display_plan_regressions import _FIXTURES, _sentence
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    from experiments.replay_turn_dataset import build_stages
    case = next(c for c in _FIXTURES['cases'] if c['baseline_cue_index'] == 121)
    sentence = _sentence(case)
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    context = PipelineContext('restart-regression', Document(Path('recorded.mp3'), (segment,)), tmp_path)
    stages = build_stages(SudachiMorphologicalAnalyzer(), tmp_path)
    start = next(i for i,s in enumerate(stages) if s.name == 'subtitle-builder')
    for stage in stages[start:]:
        context = stage.run(context).context
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    cues = json.loads((tmp_path/'recorded.json').read_text())['subtitles']
    assert len(cues) == 2
    assert cues[0]['text'].endswith('自信が持てなくて')
    assert cues[1]['text'].startswith('だから今回の実習')
    assert ''.join(''.join(c['text'].split()) for c in cues) == ''.join(sentence.text.split())
    assert cues[0]['start_char'] == 0 and cues[-1]['end_char'] == len(sentence.text)
    assert cues[0]['end_char'] == cues[1]['start_char']
    assert cues[0]['start_seconds'] == sentence.time_range.start_seconds
    assert cues[-1]['end_seconds'] == sentence.time_range.end_seconds
    assert context.document.segments[0].sentences[0] == sentence
    srt = (tmp_path/'recorded.srt').read_text()
    assert cues[0]['text'] in srt and cues[1]['text'] in srt
