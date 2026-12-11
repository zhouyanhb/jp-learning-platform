import hashlib
import json
from pathlib import Path

import pytest

from jp_learning_platform.domain import Document, PipelineContext, Segment, Sentence, Subtitle, TimeRange
from jp_learning_platform.workflow.reviewed_subtitle_timing_stage import ReviewedSubtitleTimingStage


def fixture(tmp_path):
    audio = tmp_path / 'audio.mp3'
    audio.write_bytes(b'reviewed audio')
    correction = dict(text='質問ですか？', original_start_seconds=1.0,
                      original_end_seconds=3.0, reviewed_end_seconds=2.8)
    catalog = dict(version=1, recordings=[dict(filename=audio.name,
                   sha256=hashlib.sha256(audio.read_bytes()).hexdigest(), corrections=[correction])])
    sentences = (Sentence('質問ですか？', TimeRange(1, 3)), Sentence('返事', TimeRange(3, 4)))
    segment = Segment(0, '質問ですか？返事', TimeRange(1, 4), sentences)
    subtitles = (Subtitle(1, '質問ですか？', TimeRange(1, 3), 0, 0, 6),
                 Subtitle(2, '返事', TimeRange(3, 4), 1, 0, 2))
    return PipelineContext('test', Document(audio, (segment,), subtitles), tmp_path), catalog


def run(context, catalog):
    return ReviewedSubtitleTimingStage(json.dumps(catalog)).run(context)


def test_applies_only_reviewed_end_and_records_decision(tmp_path):
    context, catalog = fixture(tmp_path)
    result = run(context, catalog)
    assert result.context.document.subtitles[0].time_range == TimeRange(1, 2.8)
    assert result.context.document.subtitles[1] == context.document.subtitles[1]
    assert result.data['decisions'][0]['status'] == 'applied'


def test_same_filename_with_different_audio_is_not_corrected(tmp_path):
    context, catalog = fixture(tmp_path)
    context.document.source_path.write_bytes(b'different audio')
    result = run(context, catalog)
    assert result.context == context
    assert result.data['decisions'][0]['reason'] == 'audio_sha256_mismatch'


def test_identical_audio_with_a_different_filename_still_matches(tmp_path):
    from dataclasses import replace
    context, catalog = fixture(tmp_path)
    renamed = tmp_path / 'renamed.mp3'
    renamed.write_bytes(context.document.source_path.read_bytes())
    context = replace(context, document=replace(context.document, source_path=renamed))
    assert run(context, catalog).data['decisions'][0]['status'] == 'applied'


@pytest.mark.parametrize('field,value', [('text', '别的字幕'), ('original_end_seconds', 3.2)])
def test_changed_cue_is_not_corrected(tmp_path, field, value):
    context, catalog = fixture(tmp_path)
    catalog['recordings'][0]['corrections'][0][field] = value
    result = run(context, catalog)
    assert result.context == context
    assert result.data['decisions'][0]['reason'] == 'cue_missing_or_ambiguous'


def test_ambiguous_cue_is_not_corrected(tmp_path):
    context, catalog = fixture(tmp_path)
    duplicate = Subtitle(2, '質問ですか？', TimeRange(1, 3))
    from dataclasses import replace
    context = replace(context, document=replace(context.document, subtitles=(context.document.subtitles[0], duplicate)))
    result = run(context, catalog)
    assert result.context == context
    assert result.data['decisions'][0]['matches'] == 2


@pytest.mark.parametrize('value', [1.0, 3.0, float('nan')])
def test_invalid_reviewed_end_is_rejected(tmp_path, value):
    context, catalog = fixture(tmp_path)
    catalog['recordings'][0]['corrections'][0]['reviewed_end_seconds'] = value
    with pytest.raises(ValueError):
        run(context, catalog)


def test_reviewed_end_survives_validation_and_both_writers(tmp_path):
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
    from jp_learning_platform.infrastructure.subtitle_quality import DomainSubtitleValidator
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage

    context, catalog = fixture(tmp_path)
    context = run(context, catalog).context
    context = SubtitleValidatorStage(DomainSubtitleValidator()).run(context).context
    SubtitleWriterStage(ListeningJsonWriter(tmp_path)).run(context)
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    payload = json.loads((tmp_path / 'audio.json').read_text())
    assert payload['subtitles'][0]['end_seconds'] == 2.8
    assert '00:00:01,000 --> 00:00:02,800' in (tmp_path / 'audio.srt').read_text()


def test_reviewed_end_can_extend_into_gap_only(tmp_path):
    from dataclasses import replace

    context, catalog = fixture(tmp_path)
    first, following = context.document.subtitles
    following = replace(following, time_range=TimeRange(3.2, 4))
    context = replace(context, document=replace(context.document, subtitles=(first, following)))
    item = catalog['recordings'][0]['corrections'][0]
    item['reviewed_end_seconds'] = 3.1
    result = run(context, catalog)
    assert result.context.document.subtitles == (replace(first, time_range=TimeRange(1, 3.1)), following)
    assert result.context.document.segments == context.document.segments
    assert result.data['decisions'][0]['status'] == 'applied'

    item['reviewed_end_seconds'] = 3.21
    result = run(context, catalog)
    assert result.context == context
    assert result.data['decisions'][0]['reason'] == 'reviewed_range_overlaps_other_cue'

    context = replace(context, document=replace(context.document, subtitles=(first,)))
    result = run(context, catalog)
    assert result.context == context
    assert result.data['decisions'][0]['reason'] == 'reviewed_extension_has_no_following_cue'


def test_automatic_tail_preserves_reviewed_neighbor_and_respects_quiet_gap(tmp_path, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    import numpy as np

    from jp_learning_platform.workflow.automatic_subtitle_tail_stage import AutomaticSubtitleTailStage

    context, catalog = fixture(tmp_path)
    first, following = context.document.subtitles
    following = replace(following, time_range=TimeRange(5.4, 6))
    context = replace(context, document=replace(context.document, subtitles=(first, following)))
    samples = np.zeros(6 * 16000, dtype='<i2')
    samples[3 * 16000:round(3.21 * 16000)] = 1000
    monkeypatch.setattr(
        'jp_learning_platform.workflow.automatic_subtitle_tail_stage.subprocess.run',
        lambda *args, **kwargs: SimpleNamespace(stdout=samples.tobytes()),
    )
    result = AutomaticSubtitleTailStage().run(context)
    assert result.context.document.subtitles == (
        replace(first, time_range=TimeRange(1, 3.33)), following,
    )
    assert result.context.document.segments == context.document.segments

    item = catalog['recordings'][0]['corrections'][0]
    item.update(text=following.text, original_start_seconds=5.4,
                original_end_seconds=6, reviewed_end_seconds=5.8)
    reviewed = ReviewedSubtitleTimingStage(json.dumps(catalog))
    assert AutomaticSubtitleTailStage(reviewed).run(context).context == context

    samples[3 * 16000:round(3.34 * 16000)] = 1000
    assert AutomaticSubtitleTailStage().run(context).context == context


def test_catalog_change_invalidates_only_this_stage_and_following():
    from jp_learning_platform.workflow.subtitle_pipeline_runner import _cumulative_stage_fingerprints
    before = ReviewedSubtitleTimingStage('{"version":1,"recordings":[]}')
    after = ReviewedSubtitleTimingStage(json.dumps({'version': 1, 'recordings': [
        {'filename': 'audio.mp3', 'sha256': 'a' * 64, 'corrections': []}]}))
    first = _cumulative_stage_fingerprints('test', (before, before, before), audio_normalizer=None)
    second = _cumulative_stage_fingerprints('test', (before, after, before), audio_normalizer=None)
    assert first[0] == second[0]
    assert first[1] != second[1]
    assert first[2] != second[2]


@pytest.mark.parametrize('catalog', [None, {}, {'version': 1, 'recordings': [None]},
    {'version': 1, 'recordings': [{'filename': 'x', 'sha256': 'bad', 'corrections': []}]},
    {'version': 1, 'recordings': [{'filename': 'x', 'sha256': 'a' * 64, 'corrections': [{}]}]}])
def test_catalog_errors_are_explained(catalog):
    with pytest.raises(ValueError, match='Invalid reviewed subtitle timing catalog'):
        ReviewedSubtitleTimingStage(json.dumps(catalog))


def test_unmatched_audio_and_cue_emit_warnings(tmp_path, caplog):
    context, catalog = fixture(tmp_path)
    context.document.source_path.write_bytes(b'changed')
    result = run(context, catalog)
    assert result.data['decisions'][0]['reason'] == 'audio_sha256_mismatch'
    assert 'audio_sha256_mismatch' in caplog.text
    context.document.source_path.write_bytes(b'reviewed audio')
    catalog['recordings'][0]['corrections'][0]['text'] = 'changed cue'
    result = run(context, catalog)
    assert result.data['decisions'][0]['reason'] == 'cue_missing_or_ambiguous'
    assert 'cue_missing_or_ambiguous' in caplog.text


def test_audio_not_in_catalog_is_explicit(tmp_path, caplog):
    context, catalog = fixture(tmp_path)
    catalog['recordings'][0]['filename'] = 'another.mp3'
    catalog['recordings'][0]['sha256'] = 'a' * 64
    result = run(context, catalog)
    assert result.data['decisions'][0]['reason'] == 'audio_not_in_catalog'
    assert 'audio_not_in_catalog' in caplog.text


def start_catalog(catalog, start=0.5):
    from copy import deepcopy
    revised = deepcopy(catalog)
    item = revised['recordings'][0]['corrections'][0]
    item.pop('reviewed_end_seconds')
    item['reviewed_start_seconds'] = start
    return revised


def test_reviewed_earlier_start_preserves_end_words_and_other_cues(tmp_path):
    context, catalog = fixture(tmp_path)
    result = run(context, start_catalog(catalog))
    assert result.context.document.subtitles[0].time_range == TimeRange(.5, 3)
    assert result.context.document.subtitles[1:] == context.document.subtitles[1:]
    assert result.context.document.segments == context.document.segments
    assert result.data['decisions'][0]['reviewed_start_seconds'] == .5
    assert 'reviewed_end_seconds' not in result.data['decisions'][0]


def test_reviewed_start_does_not_move_an_omitted_actual_end_within_identity_tolerance(tmp_path):
    from dataclasses import replace
    context, catalog = fixture(tmp_path)
    original = context.document.subtitles[0]
    context = replace(context, document=replace(context.document, subtitles=(
        replace(original, time_range=TimeRange(1, 2.9995)), context.document.subtitles[1])))
    assert run(context, start_catalog(catalog)).context.document.subtitles[0].time_range == TimeRange(.5, 2.9995)


@pytest.mark.parametrize('start', [-1, 1., 1.5, float('nan'), float('inf'), True, None, '0.5'])
def test_invalid_reviewed_starts_are_rejected(tmp_path, start):
    _, catalog = fixture(tmp_path)
    with pytest.raises(ValueError, match='Invalid reviewed subtitle timing catalog'):
        ReviewedSubtitleTimingStage(json.dumps(start_catalog(catalog, start)))


def test_correction_requires_at_least_one_reviewed_edge(tmp_path):
    _, catalog = fixture(tmp_path)
    catalog['recordings'][0]['corrections'][0].pop('reviewed_end_seconds')
    with pytest.raises(ValueError, match='reviewed start or end'):
        ReviewedSubtitleTimingStage(json.dumps(catalog))


def test_reviewed_start_cannot_overlap_previous_cue(tmp_path, caplog):
    from dataclasses import replace
    context, catalog = fixture(tmp_path)
    previous = Subtitle(1, '前の発言', TimeRange(0, .8))
    context = replace(context, document=replace(context.document, subtitles=(
        previous, replace(context.document.subtitles[0], index=2),
        replace(context.document.subtitles[1], index=3))))
    result = run(context, start_catalog(catalog))
    assert result.context == context
    assert result.data['decisions'][0]['reason'] == 'reviewed_range_overlaps_other_cue'
    assert 'reviewed_range_overlaps_other_cue' in caplog.text


def test_explicitly_reviewed_both_edges_can_be_applied(tmp_path):
    context, catalog = fixture(tmp_path)
    catalog['recordings'][0]['corrections'][0]['reviewed_start_seconds'] = .5
    assert run(context, catalog).context.document.subtitles[0].time_range == TimeRange(.5, 2.8)


def test_start_correction_still_requires_audio_and_unique_original_identity(tmp_path):
    from dataclasses import replace
    context, catalog = fixture(tmp_path)
    catalog = start_catalog(catalog)
    altered = replace(context, document=replace(context.document, subtitles=(
        replace(context.document.subtitles[0], time_range=TimeRange(1.1, 3)), context.document.subtitles[1])))
    assert run(altered, catalog).context == altered
    context.document.source_path.write_bytes(b'other audio')
    assert run(context, catalog).data['decisions'][0]['reason'] == 'audio_sha256_mismatch'


def test_reviewed_start_survives_validator_json_srt_and_audit(tmp_path):
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
    from jp_learning_platform.infrastructure.subtitle_quality import DomainSubtitleValidator
    from jp_learning_platform.infrastructure.pipeline_cache import _context_payload
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    from jp_learning_platform.cue_sentence_time_audit import audit

    context, catalog = fixture(tmp_path)
    result = run(context, start_catalog(catalog))
    context = SubtitleValidatorStage(DomainSubtitleValidator()).run(result.context).context
    SubtitleWriterStage(ListeningJsonWriter(tmp_path)).run(context)
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    payload = json.loads((tmp_path/'audio.json').read_text())
    assert payload['subtitles'][0]['start_seconds'] == .5
    assert payload['subtitles'][0]['end_seconds'] == 3.
    assert '00:00:00,500 --> 00:00:03,000' in (tmp_path/'audio.srt').read_text()
    artifact = {'stage': result.stage_name, 'status': 'succeeded',
                'context': _context_payload(context), 'data': result.data}
    rows, summary = audit(payload, reviewed_timing_artifact=artifact, reviewed_audio_path=context.document.source_path)
    assert summary['counts']['reviewed_timing_cues_verified'] == 1
    assert any(row['reviewed_timing_cue_indexes'] == '1' for row in rows)


def test_multiple_reviewed_cue_edges_survive_export_and_are_both_audited(tmp_path):
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
    from jp_learning_platform.infrastructure.subtitle_quality import DomainSubtitleValidator
    from jp_learning_platform.infrastructure.pipeline_cache import _context_payload
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    from jp_learning_platform.cue_sentence_time_audit import audit

    context, catalog = fixture(tmp_path)
    catalog = start_catalog(catalog)
    catalog['recordings'][0]['corrections'].append({
        'text': '返事', 'original_start_seconds': 3.,
        'original_end_seconds': 4., 'reviewed_end_seconds': 3.8,
    })
    result = run(context, catalog)
    assert [d['status'] for d in result.data['decisions']] == ['applied', 'applied']
    assert result.context.document.segments == context.document.segments
    context = SubtitleValidatorStage(DomainSubtitleValidator()).run(result.context).context
    SubtitleWriterStage(ListeningJsonWriter(tmp_path)).run(context)
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    payload = json.loads((tmp_path/'audio.json').read_text())
    assert [(cue['start_seconds'], cue['end_seconds']) for cue in payload['subtitles']] == [(.5, 3.), (3., 3.8)]
    artifact = {'stage': result.stage_name, 'status': 'succeeded',
                'context': _context_payload(context), 'data': result.data}
    _, summary = audit(payload, reviewed_timing_artifact=artifact, reviewed_audio_path=context.document.source_path)
    assert summary['counts']['reviewed_timing_cues_verified'] == 2
    srt = (tmp_path/'audio.srt').read_text()
    assert '00:00:00,500 --> 00:00:03,000' in srt
    assert '00:00:03,000 --> 00:00:03,800' in srt
