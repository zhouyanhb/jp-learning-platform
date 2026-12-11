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


def test_reviewed_example_orthography_is_scoped_to_the_2025_audio():
    catalog = Path('data/reviewed_transcript_corrections/catalog.json').read_text()
    resolver = ReviewedTranscriptStage(catalog)
    original = '私凛さんに伝えておきます同じ量ですから'
    result = resolver.run(context([original], '2025年07月N2听力.mp3'))
    assert result.context.document.segments[0].text == '私凛さんに伝えておきます同じ寮ですから'
    assert result.data['decisions'][0]['requires_forced_alignment']
    other = context([original], 'unrelated.mp3')
    assert resolver.run(other).context == other
    duplicate = context([original + original], '2025年07月N2听力.mp3')
    assert resolver.run(duplicate).data['decisions'][0]['status'] == 'not_applied'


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


def test_user_confirmed_okage_correction_clears_real_asr_word_times():
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    fixture = json.loads(Path('data/reviewed_transcript_corrections/2025-12-okage-asr-segment.json').read_text())
    raw = _segment_from_payload(fixture['segment'])
    source = PipelineContext('okage', Document(Path('2025年12月N2听力.mp3'), (raw,)), Path('work'))
    resolver = ReviewedTranscriptStage(Path('data/reviewed_transcript_corrections/catalog.json').read_text())
    result = resolver.run(source)
    repaired = result.context.document.segments[0]
    assert fixture['after'] in repaired.text
    assert fixture['before'] not in repaired.text
    assert repaired.text == raw.text.replace(fixture['before'], fixture['after'])
    assert 'ですね 昨日' in repaired.text  # Keep the pre-existing utterance hint.
    assert repaired.time_range == raw.time_range
    assert not repaired.sentences[0].words
    assert not repaired.sentences[0].learning_words
    assert result.data['decisions'][0]['requires_forced_alignment'] is True
    assert resolver.run(result.context).context == result.context


def test_okage_catalog_entry_does_not_replace_unrelated_money_or_another_recording():
    resolver = ReviewedTranscriptStage(Path('data/reviewed_transcript_corrections/catalog.json').read_text())
    unrelated = context(['お金が必要かもね'], '2025年12月N2听力.mp3')
    assert resolver.run(unrelated).context == unrelated
    target = '昨日ネットに店の紹介記事が出たお金かもね'
    another = context([target], '2024年12月N2听力.mp3')
    assert resolver.run(another).context == another
    repeated = context([target, target], '2025年12月N2听力.mp3')
    result = resolver.run(repeated)
    assert result.context == repeated
    assert result.data['decisions'][0]['reason'] == 'missing_or_ambiguous_source'


def test_local_correction_preserves_outside_spaces_and_maps_normalized_offsets():
    original = '前の人です　次の人は 有効なの修理になる と言いました'
    result = stage().run(context([original]))
    assert result.context.document.segments[0].text == '前の人です 次の人は 有利になる と言いました'
