from pathlib import Path
import json
from jp_learning_platform.domain import Document, PipelineContext, Segment, Sentence, TimeRange
from jp_learning_platform.workflow.reviewed_transcript_stage import ReviewedTranscriptStage


def context(texts, source='sample.mp3'):
    segments = tuple(Segment(i, t, TimeRange(i, i+1),
                     (Sentence(t, TimeRange(i, i+1)),)) for i,t in enumerate(texts))
    return PipelineContext('test', Document(Path(source), segments=segments), Path('work'))


def stage():
    return ReviewedTranscriptStage(json.dumps({'sample.mp3': {'reference': 'review.md',
        'corrections': [{'before': '有効なの修理になる', 'after': '有利になる'}]}}, ensure_ascii=False))


def test_reviewed_correction_merges_asr_spans_before_alignment_and_is_idempotent():
    first = stage().run(context(['就職に有効なの', '修理になるところを探す']))
    assert len(first.context.document.segments) == 1
    s = first.context.document.segments[0]
    assert s.text == '就職に有利になるところを探す'
    assert s.time_range == TimeRange(0, 2)
    assert not s.sentences[0].words
    assert first.data['decisions'][0]['requires_forced_alignment']
    assert stage().run(first.context).context == first.context


def test_reviewed_corrections_do_not_apply_to_another_audio_or_ambiguous_text():
    other = context(['有効なの修理になる'], source='other.mp3')
    assert stage().run(other).context == other
    duplicate = context(['有効なの修理になる有効なの修理になる'])
    result = stage().run(duplicate)
    assert result.context == duplicate
    assert result.data['decisions'][0]['occurrences'] == 2


def test_real_catalog_covers_all_reviewed_errors_in_latest_asr():
    catalog = Path('data/reviewed_transcript_corrections/catalog.json').read_text()
    patches = json.loads(catalog)['2024年12月N2听力.mp3']['corrections']
    texts = [p['before'] for p in patches]
    result = ReviewedTranscriptStage(catalog).run(context(texts, '2024年12月N2听力.mp3'))
    assert all(d['status'] == 'applied' for d in result.data['decisions'])
    assert len(result.data['decisions']) == len(patches)


def test_catalog_content_invalidates_downstream_cache():
    from jp_learning_platform.workflow.subtitle_pipeline_runner import _cumulative_stage_fingerprints
    first = _cumulative_stage_fingerprints('test', (stage(),), audio_normalizer=None)
    changed = ReviewedTranscriptStage(stage().catalog_json.replace('有利になる', '有利になる場所'))
    second = _cumulative_stage_fingerprints('test', (changed,), audio_normalizer=None)
    assert first != second


def test_pipeline_places_reviewed_corrections_before_alignment():
    from types import SimpleNamespace
    from jp_learning_platform.workflow.subtitle_pipeline_runner import SubtitlePipelineRunner
    runner = SubtitlePipelineRunner(
        audio_loader=SimpleNamespace(load=lambda *a: None),
        transcriber=SimpleNamespace(transcribe=lambda *a: None),
        builder=SimpleNamespace(build=lambda *a: None),
        writer=SimpleNamespace(write=lambda *a: None),
        aligner=SimpleNamespace(align=lambda *a: None),
        reviewed_corrections_json=stage().catalog_json,
    )
    names = [s.name for s in runner._stages()]
    assert names.index('whisper') < names.index('reviewed-transcript-corrections') < names.index('whisperx-alignment')
