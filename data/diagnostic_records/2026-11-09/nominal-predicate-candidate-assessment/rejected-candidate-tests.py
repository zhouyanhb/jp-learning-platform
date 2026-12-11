"""Protect a syntactic construction, not a recording-specific substring."""
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace as M

import pytest

from jp_learning_platform.infrastructure import word_subtitle_builder as builder
from jp_learning_platform.infrastructure.japanese_display_syntax import DependencyToken as T


def analysis():
    # 読む本もあり: an attributive predicate, nominal, case marker and predicate.
    morph = (M(surface='読む', part_of_speech=('動詞', '一般')),
             M(surface='本', part_of_speech=('名詞', '普通名詞', '一般')),
             M(surface='も', part_of_speech=('助詞', '係助詞')),
             M(surface='あり', part_of_speech=('動詞', '非自立可能')))
    tokens = (T(0, 2, 2, 3, 'acl', 'VERB'), T(2, 3, 4, 6, 'nsubj', 'NOUN'),
              T(3, 4, 2, 3, 'case', 'ADP'), T(4, 6, 4, 6, 'ROOT', 'VERB'))
    return morph, tokens


def test_span_includes_attributive_modifier_not_only_the_particle_join():
    morph, tokens = analysis()
    assert builder._nominal_predicate_spans('読む本もあり', morph, tokens) == ((0, 6),)
    # The recorded parser attaches the local predicate back to its nominal.
    tokens = tokens[:-1] + (T(4, 6, 2, 3, 'dep', 'VERB'),)
    assert builder._nominal_predicate_spans('読む本もあり', morph, tokens) == ((0, 6),)


@pytest.mark.parametrize('missing', ['morphology', 'nominal', 'case', 'link', 'syntax', 'surface'])
def test_disagreement_or_insufficient_evidence_abstains(missing):
    morph, tokens = analysis()
    if missing == 'morphology':
        morph = morph[:-1] + (M(surface='あり', part_of_speech=('動詞', '一般')),)
    elif missing == 'nominal':
        morph = morph[:1] + (M(surface='本', part_of_speech=('副詞',)),) + morph[2:]
    elif missing == 'case':
        tokens = tuple(replace(t, relation='discourse') if t.start == 3 else t for t in tokens)
    elif missing == 'link':
        tokens = tuple(replace(t, head_start=0) if t.start == 2 else t for t in tokens)
    elif missing == 'syntax':
        tokens = ()
    else:
        morph = (M(surface='読んだ', part_of_speech=('動詞',)),) + morph[1:]
    assert builder._nominal_predicate_spans('読む本もあり', morph, tokens) == ()


def test_whitespace_preserves_original_coordinates():
    morph, _ = analysis()
    tokens = (T(0,2,3,4,'acl','VERB'), T(3,4,6,8,'nsubj','NOUN'),
              T(4,5,3,4,'case','ADP'), T(6,8,6,8,'ROOT','VERB'))
    assert builder._nominal_predicate_spans('読む 本も あり', morph, tokens) == ((0,8),)


@pytest.mark.parametrize('text,phrase', [
    ('問題もあり、対策を考えています', '問題もあり'),
    ('参加できる人もいて、相談できます', '参加できる人もい'),
    ('資料を読むこともでき、便利です', '資料を読むこともでき'),
    ('古い建物を直した場所もあり、見学できます', '古い建物を直した場所もあり'),
    ('予定はありますが、変更できます', '予定はあり'),
])
def test_real_analyses_recognize_different_nominals_particles_and_predicates(text, phrase):
    pytest.importorskip('sudachipy')
    pytest.importorskip('ja_ginza')
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
    spans = builder._nominal_predicate_spans(text, SudachiMorphologicalAnalyzer().analyze(text),
                                             GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text))
    assert phrase in [text[a:b] for a,b in spans]


@pytest.mark.parametrize('text', [
    '資料を読んだところで、連絡してください',
    'その案は、ありますか',
    '問題は解決しましたので次に進みます',
])
def test_punctuation_clause_end_and_independent_predicate_are_not_guarded(text):
    pytest.importorskip('sudachipy')
    pytest.importorskip('ja_ginza')
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
    assert builder._nominal_predicate_spans(text, SudachiMorphologicalAnalyzer().analyze(text),
                                           GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text)) == ()


def test_recorded_case_survives_build_merge_validation_and_both_exports(tmp_path):
    pytest.importorskip('sudachipy')
    pytest.importorskip('ja_ginza')
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    from experiments.replay_turn_dataset import build_stages
    path = Path(__file__).parents[1]/'data/subtitle_display_regressions/n2_2018_07_nominal_predicate.json'
    case = json.loads(path.read_text()); payload = case['sentence']
    segment = _segment_from_payload({'position': 0, 'text': payload['text'],
                                     'time_range': payload['time_range'], 'sentences': [payload]})
    original = segment.sentences[0]
    context = PipelineContext('nominal-predicate', Document(Path('recorded.mp3'), (segment,)), tmp_path)
    stages = build_stages(SudachiMorphologicalAnalyzer(), tmp_path)
    start = next(i for i, s in enumerate(stages) if s.name == 'subtitle-builder')
    for stage in stages[start:]:
        context = stage.run(context).context
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    cues = json.loads((tmp_path/'recorded.json').read_text())['subtitles']
    expected = ['全国の例を調べてみますと自治体が空き家を管理し',
                '商業施設として再生させているところもあり人を呼び込むことにつながっている例もあります']
    assert [c['text'] for c in cues] == expected
    assert any(case['required_connection'] in c['text'] for c in cues)
    assert ''.join(c['text'] for c in cues) == original.text
    assert context.document.segments[0].sentences[0] == original  # word times and source metadata preserved
    assert cues[0]['start_char'] == 0 and cues[-1]['end_char'] == len(original.text)
    assert all(a['end_char'] == b['start_char'] for a,b in zip(cues,cues[1:]))
    assert cues[0]['start_seconds'] == original.time_range.start_seconds
    assert cues[-1]['end_seconds'] == original.time_range.end_seconds
    srt = (tmp_path/'recorded.srt').read_text()
    assert all(text in srt for text in expected)
