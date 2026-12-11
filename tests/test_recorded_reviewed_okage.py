"""A local word correction must not erase the original utterance boundary."""
import json
from pathlib import Path

import pytest

pytest.importorskip('sudachipy')
pytest.importorskip('ja_ginza')

from experiments.replay_turn_dataset import build_stages
from jp_learning_platform.domain import Document, PipelineContext
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage


def test_corrected_recorded_alignment_keeps_two_utterances_and_regenerates_learning_word(tmp_path):
    fixture = json.loads(Path('data/reviewed_transcript_corrections/2025-12-okage-aligned-segment.json').read_text())
    segment = _segment_from_payload(fixture['segment'])
    assert 'ですね 昨日' in segment.text
    context = PipelineContext('okage-export', Document(Path('2025年12月N2听力.mp3'), (segment,)), tmp_path)
    for stage in build_stages(SudachiMorphologicalAnalyzer(), tmp_path):
        context = stage.run(context).context
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    output = json.loads((tmp_path/'2025年12月N2听力.json').read_text())
    assert [cue['text'] for cue in output['subtitles']] == [
        '店長ランチのお客様まだたくさんお並びですね',
        '昨日ネットに店の紹介記事が出たおかげかもね',
    ]
    sentence = output['segments'][0]['sentences'][1]
    words = sentence['learning_words']
    assert not any(word['text'] == 'お金' for word in words)
    okage = next(word for word in words if word['text'] == 'おかげ')
    assert okage['reading'] == 'オカゲ'
    assert okage['timing_estimated'] is False
    assert sentence['text'][okage['source_start_char']:okage['source_end_char']] == 'おかげ'
    srt = (tmp_path/'2025年12月N2听力.srt').read_text()
    assert '昨日ネットに店の紹介記事が出たおかげかもね' in srt
    assert 'お金' not in srt
