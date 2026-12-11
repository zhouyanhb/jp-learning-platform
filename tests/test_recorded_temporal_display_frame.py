"""Display-only regression with real normalized development input."""
import json
from pathlib import Path

import pytest

pytest.importorskip('sudachipy')
pytest.importorskip('ja_ginza')

from jp_learning_platform.domain import Document, PipelineContext
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
from experiments.replay_turn_dataset import build_stages


@pytest.mark.parametrize('filename,expected', [
    ('n2_2010_07_temporal_frame.json', [
        'もちろん不動産屋にも行ったんだけど、',
        '不動産屋に行く前に家賃とか日当たりとか、気になる条件をノートに書き出して整理してみたよ',
    ]),
    ('n2_2010_07_reported_thought.json', [
        '地震が来た時のために何かしとかなくちゃって思ってるんだけど、',
        '実際にどういうことをすればいいのかな',
    ]),
])
def test_recorded_temporal_frame_stays_together_through_export(tmp_path, filename, expected):
    path = Path(__file__).parents[1] / 'data/subtitle_display_regressions' / filename
    case = json.loads(path.read_text())
    payload = case['sentence']
    segment = _segment_from_payload({'position': 0, 'text': payload['text'],
                                     'time_range': payload['time_range'], 'sentences': [payload]})
    original = segment.sentences[0]
    context = PipelineContext('temporal-display', Document(Path('recorded.mp3'), (segment,)), tmp_path)
    stages = build_stages(SudachiMorphologicalAnalyzer(), tmp_path)
    start = next(i for i, stage in enumerate(stages) if stage.name == 'subtitle-builder')
    for stage in stages[start:]:
        context = stage.run(context).context
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    output = json.loads((tmp_path/'recorded.json').read_text())
    cues = output['subtitles']
    assert [cue['text'] for cue in cues] == expected
    if 'required_connection' in case:
        assert any(case['required_connection'] in cue['text'] for cue in cues)
    assert ''.join(cue['text'] for cue in cues) == original.text
    assert cues[0]['start_char'] == 0 and cues[-1]['end_char'] == len(original.text)
    assert all(a['end_char'] == b['start_char'] for a,b in zip(cues,cues[1:]))
    assert cues[0]['start_seconds'] == original.time_range.start_seconds
    assert cues[-1]['end_seconds'] == original.time_range.end_seconds
    assert context.document.segments[0].sentences[0] == original
    blocks = (tmp_path/'recorded.srt').read_text().split('\n\n')
    assert all(any(text in block for block in blocks) for text in expected)


@pytest.mark.parametrize('text,head', [
    ('資料を読む前に連絡してください', '前'),
    ('会議が終わった後で電話してください', '後'),
    ('慌てて出かける時に忘れ物をしました', '時'),
])
def test_real_temporal_modifiers_are_recognized(text, head):
    from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
    from jp_learning_platform.infrastructure.word_subtitle_builder import _temporal_modifier_spans
    analyzer = SudachiMorphologicalAnalyzer()
    spans = _temporal_modifier_spans(text, analyzer.analyze(text),
                                    GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text))
    assert any(end == text.index(head) for start, end in spans)


@pytest.mark.parametrize('text', [
    '新しい本を読んで、前に買った資料を整理します',
    '天気がいいので出かけます',
    '予定はまだ前のままです',
])
def test_independent_or_unmodified_adverbial_heads_are_not_protected(text):
    from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
    from jp_learning_platform.infrastructure.word_subtitle_builder import _temporal_modifier_spans
    assert _temporal_modifier_spans(text, SudachiMorphologicalAnalyzer().analyze(text),
                                   GinzaDisplaySyntaxAnalyzer().analyze_dependencies(text)) == ()
