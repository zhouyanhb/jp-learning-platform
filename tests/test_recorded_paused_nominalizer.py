"""Recorded morphology/replay regression; not a speaker classifier evaluation."""
import json
from pathlib import Path

import pytest

pytest.importorskip('sudachipy')
pytest.importorskip('ja_ginza')

from jp_learning_platform.domain import Document, PipelineContext
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
from experiments.replay_turn_dataset import build_stages


def test_recorded_nominalized_restart_survives_build_merge_validate_and_writers(tmp_path):
    path = Path(__file__).parents[1] / 'data/language_sentence_boundaries/n2_2023_12_paused_nominalizer.json'
    case = json.loads(path.read_text())
    segments = tuple(_segment_from_payload(s) for s in case['artifacts']['02_align.json']['segments'])
    context = PipelineContext('recorded-nominalizer', Document(Path('recorded.mp3'), segments), tmp_path)
    analyzer = SudachiMorphologicalAnalyzer()
    # Exercise actual Sudachi/GiNZA and the shared downstream stages, including validator.
    # Missing local audio means audio-dependent stages cannot verify playback timing.
    for stage in build_stages(analyzer, tmp_path):
        context = stage.run(context).context
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    result = json.loads((tmp_path / 'recorded.json').read_text())
    sentences = [s['text'] for seg in result['segments'] for s in seg['sentences']]
    cues = result['subtitles']
    left, right = case['left_tail'], case['right_head']
    for texts in (sentences, [c['text'] for c in cues]):
        assert any(left in text for text in texts)
        assert any(right in text for text in texts)
        assert not any(left in text and right in text for text in texts)
    left_cue = next(c for c in cues if left in c['text'])
    right_cue = next(c for c in cues if right in c['text'])
    assert left_cue['end_seconds'] <= right_cue['start_seconds']
    blocks = (tmp_path / 'recorded.srt').read_text().split('\n\n')
    assert not any(left in block and right in block for block in blocks)
    original = ''.join(w.text for seg in segments for s in seg.sentences for w in s.words)
    final = ''.join(w.text for seg in context.document.segments for s in seg.sentences for w in s.words)
    assert original == final
