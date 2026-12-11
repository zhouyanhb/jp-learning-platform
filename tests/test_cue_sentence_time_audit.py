import csv
import json

import pytest

from jp_learning_platform.cue_sentence_time_audit import audit, main


def word(text, start, end):
    return {'text': text, 'start_seconds': start, 'end_seconds': end}


def document(sentences, cues):
    by_index = {s.get('index'): s for s in sentences if 'index' in s}
    for item in cues:
        source = by_index.get(item.get('source_sentence_index'))
        a, b = item.get('start_char'), item.get('end_char')
        if source and not item.get('text') and isinstance(a, int) and isinstance(b, int):
            item['text'] = source['text'][a:b]
    return {'schema_version': '1.8',
            'segments': [{'sentences': sentences}],
            'subtitles': cues}


def sentence(index, text, start, end, words):
    return {'index': index, 'text': text, 'start_seconds': start, 'end_seconds': end, 'words': words}


def cue(n, index, start, end, a, b, text=''):
    return {'index': n, 'text': text, 'start_seconds': start, 'end_seconds': end,
            'source_sentence_index': index, 'start_char': a, 'end_char': b}


def test_cue_cut_short_inside_a_stretched_word_is_reported_with_the_shortfall():
    words = [word('し', 0.0, 0.3), word('か', 0.3, 13.5), word('4', 13.5, 14.0), word('番', 14.0, 14.4)]
    doc = document([sentence(0, 'しか4番', 0.0, 14.4, words)], [cue(1, 0, 0.0, 10.0, 0, 4)])
    rows, summary = audit(doc)
    assert [r['issues'] for r in rows] == ['cue_ends_before_sentence long_word_candidate']
    row = rows[0]
    assert row['end_shortfall_seconds'] == 4.4 and row['longest_word'] == 'か'
    assert row['longest_word_seconds'] == 13.2
    assert summary['counts']['cue_ends_before_sentence'] == 1 and 'Not an error rate' in summary['note']


def test_well_formed_split_sentence_has_no_issues():
    words = [word('あ', 0.0, 1.0), word('い', 1.0, 2.0), word('う', 2.0, 3.0), word('え', 3.0, 4.0)]
    cues = [cue(1, 0, 0.0, 2.0, 0, 2), cue(2, 0, 2.0, 4.0, 2, 4)]
    rows, summary = audit(document([sentence(0, 'あいうえ', 0.0, 4.0, words)], cues))
    assert rows == [] and summary['counts']['cues'] == 2


def test_cues_that_do_not_touch_and_cues_outside_the_sentence_are_reported():
    words = [word('あ', 1.0, 2.0), word('い', 2.0, 3.0), word('う', 3.0, 4.0), word('え', 4.0, 5.0)]
    cues = [cue(1, 0, 0.5, 2.0, 0, 2), cue(2, 0, 2.5, 5.5, 2, 4)]
    rows, _ = audit(document([sentence(0, 'あいうえ', 1.0, 5.0, words)], cues))
    assert set(rows[0]['issues'].split()) == {'cue_starts_before_sentence', 'cue_ends_after_sentence', 'cue_gap'}


def test_a_long_pause_between_words_counts_as_an_internal_gap_even_without_a_stretched_word():
    words = [word('あ', 0.0, 0.4), word('い', 6.0, 6.4)]
    rows, _ = audit(document([sentence(0, 'あい', 0.0, 6.4, words)], [cue(1, 0, 0.0, 6.4, 0, 2)]))
    assert rows[0]['issues'] == 'long_word_gap_candidate'
    assert rows[0]['max_word_gap_seconds'] == 5.6 and rows[0]['max_word_gap_after_position'] == 0


def test_sentences_without_cues_are_counted_not_silently_dropped():
    doc = document([sentence(0, 'あ', 0.0, 1.0, [word('あ', 0.0, 1.0)])], [])
    rows, summary = audit(doc)
    assert rows == [] and summary['counts']['sentences_without_cues'] == 1


def lword(text, a, b, start, end, **extra):
    return {'text': text, 'source_start_char': a, 'source_end_char': b,
            'start_seconds': start, 'end_seconds': end, 'timing_estimated': False, **extra}


def with_learning_words(doc, words):
    doc['segments'][0]['sentences'][0]['learning_words'] = words
    return doc


def test_first_cue_stopping_before_its_word_ends_is_reported_even_when_sentence_ends_match():
    words = [word('あ', 0.0, 1.0), word('い', 1.0, 6.0), word('う', 6.0, 7.0)]
    cues = [cue(1, 0, 0.0, 3.0, 0, 2), cue(2, 0, 3.0, 7.0, 2, 3)]
    doc = with_learning_words(document([sentence(0, 'あいう', 0.0, 7.0, words)], cues),
                              [lword('あ', 0, 1, 0.0, 1.0), lword('い', 1, 2, 1.0, 6.0), lword('う', 2, 3, 6.0, 7.0)])
    rows, summary = audit(doc)
    assert 'cue_ends_before_sentence' not in rows[0]['issues']
    assert 'cue_ends_before_word' in rows[0]['issues'] and 'cue 1 ends 3.000s before word' in rows[0]['coverage_detail']
    assert summary['counts']['learning_words_checked'] == 3


def test_a_word_split_over_two_cues_is_not_required_in_full_by_both():
    words = [word('あいう', 0.0, 1.5)]
    cues = [cue(1, 0, 0.0, 0.8, 0, 2), cue(2, 0, 0.8, 1.5, 2, 3)]
    doc = with_learning_words(document([sentence(0, 'あいう', 0.0, 1.5, words)], cues),
                              [lword('あいう', 0, 3, 0.0, 1.5)])
    rows, summary = audit(doc)
    assert rows == [] and summary['counts']['learning_words_checked'] == 1


def test_split_word_whose_last_cue_stops_early_is_reported_once_on_that_cue():
    words = [word('あいう', 0.0, 1.5)]
    cues = [cue(1, 0, 0.0, 0.8, 0, 2), cue(2, 0, 0.8, 1.2, 2, 3)]
    doc = with_learning_words(document([sentence(0, 'あいう', 0.0, 1.5, words)], cues),
                              [lword('あいう', 0, 3, 0.0, 1.5)])
    rows, _ = audit(doc)
    assert rows[0]['coverage_detail'].count('cue 2 ends') == 1 and 'cue 1' not in rows[0]['coverage_detail']


@pytest.mark.parametrize(('cue_times', 'expected'), [
    (((0.0, 0.5), (0.5, 4.0)), 'cue_ends_before_word'),
    (((0.0, 2.5), (2.5, 4.0)), 'cue_starts_after_word'),
])
def test_split_word_endpoint_must_fall_inside_corresponding_cue(cue_times, expected):
    cues = [cue(1, 0, *cue_times[0], 0, 1), cue(2, 0, *cue_times[1], 1, 2)]
    doc = with_learning_words(document([sentence(0, 'あい', 0.0, 4.0, [])], cues),
                              [lword('あい', 0, 2, 1.0, 2.0)])
    rows, summary = audit(doc)
    assert expected in rows[0]['issues']
    assert summary['counts']['learning_words_checked_partial'] == 1
    assert summary['counts']['learning_words_checked_with_issues'] == 1


@pytest.mark.parametrize('ranges', [
    [(None, None)], [(0, 1)], [(0, 2), (1, 3)],
])
def test_missing_gapped_or_overlapping_source_ranges_are_not_checked(ranges):
    cues = [cue(i + 1, 0, 0.0, 3.0, a, b) for i, (a, b) in enumerate(ranges)]
    doc = with_learning_words(document([sentence(0, 'あいう', 0.0, 3.0, [])], cues),
                              [lword('あいう', 0, 3, 0.0, 3.0)])
    rows, summary = audit(doc)
    assert summary['counts']['learning_words_checked'] == 0
    assert summary['counts']['learning_words_not_checked_unmapped'] == 1
    assert 'unmapped or ambiguous' in rows[0]['coverage_detail']


@pytest.mark.parametrize(('changes', 'counter'), [
    ({'source_start_char': 8, 'source_end_char': 9}, 'invalid_range'),
    ({'source_start_char': 1, 'source_end_char': 1}, 'invalid_range'),
    ({'start_seconds': 2.0, 'end_seconds': 1.0}, 'invalid_time'),
    ({'start_seconds': 0.0, 'end_seconds': 4.0}, 'invalid_time'),
    ({'start_seconds': float('nan')}, 'invalid_time'),
    ({'text': '別'}, 'source_text_mismatch'),
    ({'timing_estimated': None}, 'timing_unknown'),
])
def test_invalid_word_data_is_counted_as_unchecked(changes, counter):
    item = lword('あ', 0, 1, 0.0, 1.0)
    item.update(changes)
    doc = with_learning_words(document([sentence(0, 'あ', 0.0, 1.0, [])],
                                       [cue(1, 0, 0.0, 1.0, 0, 1)]), [item])
    rows, summary = audit(doc)
    assert summary['counts']['learning_words_checked'] == 0
    assert summary['counts'][f'learning_words_not_checked_{counter}'] == 1
    assert counter in rows[0]['coverage_detail']


def test_missing_cues_count_every_word_as_unmapped():
    doc = with_learning_words(document([sentence(0, 'あ', 0.0, 1.0, [])], []),
                              [lword('あ', 0, 1, 0.0, 1.0)])
    rows, summary = audit(doc)
    assert summary['counts']['sentences_without_cues'] == 1
    assert summary['counts']['learning_words_not_checked_unmapped'] == 1
    assert 'sentence_without_cues' in rows[0]['issues']


def test_split_word_mapping_handles_spaces_and_three_cues():
    cues = [cue(1, 0, 0.0, 0.7, 0, 1), cue(2, 0, 0.7, 1.1, 1, 3), cue(3, 0, 1.1, 1.5, 3, 4)]
    doc = with_learning_words(document([sentence(0, 'あ いう', 0.0, 1.5, [])], cues),
                              [lword('あいう', 0, 4, 0.0, 1.5)])
    rows, summary = audit(doc)
    assert rows == []
    assert summary['counts']['learning_words_checked_partial'] == 1
    assert summary['counts']['learning_words_checked_without_issues'] == 1


def test_duplicate_or_partially_missing_sentence_indexes_are_rejected():
    s = sentence(0, 'あ', 0.0, 1.0, [])
    with pytest.raises(ValueError, match='Duplicate sentence index'):
        audit(document([s, s], []))
    with pytest.raises(ValueError, match='Every sentence'):
        audit(document([s, {'text': 'い'}], []))


def test_cue_text_mismatch_is_not_used_to_map_words():
    doc = with_learning_words(document([sentence(0, 'あ', 0.0, 1.0, [])],
                                       [cue(1, 0, 0.0, 1.0, 0, 1, text='別')]),
                              [lword('あ', 0, 1, 0.0, 1.0)])
    rows, summary = audit(doc)
    assert summary['counts']['cues_with_source_text_mismatch'] == 1
    assert summary['counts']['learning_words_not_checked_unmapped'] == 1
    assert 'unmapped' in rows[0]['coverage_detail']


def test_missing_learning_words_and_invalid_raw_times_are_not_silent_passes():
    s = sentence(0, 'あい', 0.0, 2.0, [word('あ', 0.0, 1.0), word('い', 2.0, 1.0)])
    rows, summary = audit(document([s], [cue(1, 0, 0.0, 2.0, 0, 2)]))
    assert rows == []
    assert summary['counts']['sentences_without_learning_words'] == 1
    assert summary['counts']['raw_words_not_checked_invalid_time'] == 1
    assert summary['counts']['learning_words_checked'] == 0


def test_endpoint_tolerance_is_explicit_and_configurable():
    doc = with_learning_words(document([sentence(0, 'あ', 0.0, 1.0, [])],
                                       [cue(1, 0, 0.0, .97, 0, 1)]),
                              [lword('あ', 0, 1, 0.0, 1.0)])
    rows, _ = audit(doc)
    assert rows == []
    rows, summary = audit(doc, tolerance=0)
    assert 'cue_ends_before_word' in rows[0]['issues']
    assert summary['tolerance'] == 0


def test_words_without_range_time_or_with_estimated_time_are_counted_not_checked():
    words = [word('あ', 0.0, 1.0)]
    doc = with_learning_words(document([sentence(0, 'あ', 0.0, 1.0, words)], [cue(1, 0, 0.0, 0.2, 0, 1)]),
                              [lword('あ', 0, 1, 0.0, 1.0, timing_estimated=True),
                               {'text': 'あ', 'source_start_char': None, 'source_end_char': None,
                                'start_seconds': 0.0, 'end_seconds': 1.0}])
    rows, summary = audit(doc)
    assert summary['counts']['learning_words_not_checked_estimated_time'] == 1
    assert summary['counts']['learning_words_not_checked_no_range_or_time'] == 1
    assert 'cue_ends_before_word' not in ' '.join(r['issues'] for r in rows)


def test_unsupported_formats_are_rejected_and_unusable_cues_counted():
    with pytest.raises(ValueError):
        audit({'segments': []})
    legacy = document([{'text': 'あ', 'start_seconds': 0.0, 'end_seconds': 1.0, 'words': []}],
                      [{'text': 'あ', 'start_seconds': 0.0, 'end_seconds': 1.0}])
    with pytest.raises(ValueError):
        audit(legacy)
    doc = document([sentence(0, 'あ', 0.0, 1.0, [word('あ', 0.0, 1.0)])],
                   [cue(1, 5, 0.0, 1.0, 0, 1), {'index': 2, 'text': 'x', 'start_seconds': 0.0, 'end_seconds': 1.0,
                                                'source_sentence_index': None}])
    _, summary = audit(doc)
    assert summary['counts']['cues_with_dangling_sentence_index'] == 1
    assert summary['counts']['cues_without_source_sentence'] == 1
    assert summary['counts']['sentences_without_cues'] == 1


def test_cli_writes_outputs_and_refuses_overwrite(tmp_path):
    words = [word('し', 0.0, 0.3), word('か', 0.3, 13.5)]
    path = tmp_path / 'out.json'
    path.write_text(json.dumps(document([sentence(0, 'しか', 0.0, 13.5, words)], [cue(1, 0, 0.0, 10.0, 0, 2)])),
                    encoding='utf-8')
    csv_path, summary_path = tmp_path / 'a.csv', tmp_path / 'a.json'
    assert main([str(path), '--output-csv', str(csv_path), '--output-summary', str(summary_path)]) == 0
    with csv_path.open(encoding='utf-8-sig', newline='') as file:
        rows = list(csv.DictReader(file))
    assert rows[0]['issues'] == 'cue_ends_before_sentence long_word_candidate'
    assert json.loads(summary_path.read_text(encoding='utf-8'))['schema_version'] == '1.8'
    bad = tmp_path / 'bad.json'
    bad.write_text('{"segments": []}', encoding='utf-8')
    with pytest.raises(SystemExit):
        main([str(bad), '--output-csv', str(tmp_path / 'e.csv'), '--output-summary', str(tmp_path / 'e.json')])
    with pytest.raises(SystemExit):
        main([str(path), '--output-csv', str(csv_path), '--output-summary', str(tmp_path / 'b.json')])
    with pytest.raises(SystemExit):
        main([str(tmp_path / 'a.json'), '--output-csv', str(tmp_path / 'c.csv'), '--output-summary', str(tmp_path / 'd.json')])


def test_cli_rejects_same_output_path_and_nonfinite_settings(tmp_path):
    path = tmp_path / 'input.json'
    path.write_text(json.dumps(document([], [])), encoding='utf-8')
    output = tmp_path / 'shared.csv'
    with pytest.raises(SystemExit):
        main([str(path), '--output-csv', str(output), '--output-summary', str(output)])
    assert not output.exists()
    for option in ('--tolerance', '--long-gap-seconds'):
        with pytest.raises(SystemExit):
            main([str(path), '--output-csv', str(tmp_path / 'a.csv'),
                  '--output-summary', str(tmp_path / 'a.json'), option, 'nan'])


def test_reviewed_timing_is_marked_without_hiding_original_issue(tmp_path):
    import hashlib
    audio = tmp_path / 'audio.mp3'
    audio.write_bytes(b'audio')
    cues = [cue(1, 0, 0.0, 0.8, 0, 1)]
    doc = with_learning_words(document([sentence(0, 'あ', 0.0, 1.0, [word('あ', 0., 1.)])], cues),
                              [lword('あ', 0, 1, 0., 1.)])
    doc['run_id'] = 'run'
    item = dict(cues[0]); item['time_range'] = {'start_seconds': item.pop('start_seconds'), 'end_seconds': item.pop('end_seconds')}
    artifact = {'stage': 'reviewed-subtitle-timing', 'status': 'succeeded',
                'context': {'run_id': 'run', 'document': {'subtitles': [item]}},
                'data': {'audio_sha256': hashlib.sha256(b'audio').hexdigest(),
                         'decisions': [{'status': 'applied', 'subtitle_index': 1,
                                        'text': 'あ', 'original_start_seconds': 0.,
                                        'original_end_seconds': 1., 'reviewed_end_seconds': 0.8}]}}
    rows, summary = audit(doc, reviewed_timing_artifact=artifact, reviewed_audio_path=audio)
    assert 'cue_ends_before_word' in rows[0]['issues']
    assert rows[0]['reviewed_timing_cue_indexes'] == '1'
    assert summary['counts']['reviewed_timing_cues_verified'] == 1
    artifact['data']['audio_sha256'] = '0' * 64
    with pytest.raises(ValueError, match='SHA-256'):
        audit(doc, reviewed_timing_artifact=artifact, reviewed_audio_path=audio)
    artifact['data']['audio_sha256'] = hashlib.sha256(b'audio').hexdigest()
    artifact['context']['document']['subtitles'][0]['text'] = 'い'
    with pytest.raises(ValueError, match='subtitles differ'):
        audit(doc, reviewed_timing_artifact=artifact, reviewed_audio_path=audio)
