"""Paired alternatives must survive cross-ASR sentence reconstruction."""
import json
from pathlib import Path
import pytest

from jp_learning_platform.domain import Document, PipelineContext
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.japanese_clause_links import paired_alternative_offsets
from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from experiments.replay_turn_dataset import build_stages


def test_recorded_alternatives_survive_full_downstream_pipeline(tmp_path):
    fixture = Path(__file__).parents[1] / 'data/language_sentence_boundaries/n2_2025_07_paired_alternatives.json'
    segments = tuple(_segment_from_payload(s) for s in json.loads(fixture.read_text())['segments'])
    context = PipelineContext('paired-alternatives', Document(Path('recorded.mp3'), segments), tmp_path)
    original_words = tuple(w for g in segments for s in g.sentences for w in s.words)
    for stage in build_stages(SudachiMorphologicalAnalyzer(), tmp_path):
        context = stage.run(context).context
    sentences = [s for g in context.document.segments for s in g.sentences]
    combined = next(s for s in sentences if '飛び回' in s.text)
    assert '寝ているかあくびをしているか' in combined.text
    assert not combined.is_question
    assert not any(s.is_question for s in sentences)
    cues = [c for c in context.document.subtitles if '他の子' in c.text or 'この子は' in c.text]
    assert [c.text for c in cues] == [
        '他の子は元気に飛び回って自分をアピールしていましたが',
        'この子はずっと寝ているかあくびをしているかマイペースな猫だなと思いました',
    ]
    assert cues[0].time_range.end_seconds <= cues[1].time_range.start_seconds
    assert tuple(w for s in sentences for w in s.words) == original_words
    result = json.loads((tmp_path / 'recorded.json').read_text())
    assert not any('？' in s['text'] for s in result['subtitles'])


@pytest.mark.parametrize('text', [
    'この子は寝ているかあくびをしているかマイペースな猫だと思いました',
    '彼は本を読むか音楽を聴くか好きなことをして過ごす',
])
def test_plain_alternatives_share_a_following_governor(text):
    offsets = paired_alternative_offsets(text, GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text))
    assert offsets
    assert all(text[i-1] == 'か' for i in offsets)


@pytest.mark.parametrize('text', [
    '寝ていますかあくびをしていますか',
    '寝ているか？あくびをしているか聞いた',
    '行きますか帰りますか予定を教えてください',
    '何を食べるか教えてください',
    'この子は寝ているから静かです',
])
def test_questions_and_nonpaired_ka_do_not_supply_merge_evidence(text):
    assert not paired_alternative_offsets(text, GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text))
