import csv
import json
from pathlib import Path

import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure.alignment_tail_repairer import AudioAlignmentTailRepairer
import jp_learning_platform.tail_repair_replay as replay_module
from jp_learning_platform.tail_repair_replay import (
    check_provenance, compare_decisions, comparison_status, default_probe, main, replay,
)


def word(text, start, end):
    return {'text': text, 'time_range': {'start_seconds': start, 'end_seconds': end}}


def sentence(words, text='あいう'):
    return {'text': text, 'words': words}


def doc(*segments):
    return {'segments': [{'position': n, 'sentences': sentences} for n, sentences in enumerate(segments)]}


def calm(n=8):
    return [word('あ', i * .12, (i + 1) * .12) for i in range(n)]


def probe_returning(state, value=None):
    def probe(path, start, end, earliest_end):
        return state, value
    return probe


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / 'a.wav'
    path.write_bytes(b'x')
    return path


def test_experiment_threshold_suggests_an_end_but_the_production_default_does_not_change(audio):
    d = doc([sentence(calm() + [word('ね', .96, 2.24)])])
    rows, counts = replay(d, audio, min_duration=1.0, probe=probe_returning('quiet_tail_found', 1.2))
    row = rows[-1]
    assert row['experiment_would_change'] is True and row['suggested_end'] == 1.2
    assert row['production_default_would_change'] is False   # 1.28 s is below the default 2 s
    assert row['shortening_seconds'] == 1.04 and counts['production_default_would_change'] == 0


def test_default_thresholds_report_both_rules_as_changing(audio):
    d = doc([sentence(calm() + [word('す', .96, 12.0)])])
    rows, _ = replay(d, audio, probe=probe_returning('quiet_tail_found', 1.5))
    assert rows[-1]['production_default_would_change'] is True and rows[-1]['experiment_would_change'] is True


def test_detector_not_run_when_no_condition_asks_for_it(audio):
    calls = []
    d = doc([sentence(calm() + [word('い', .96, 1.96)])])
    rows, _ = replay(d, audio, probe=lambda *a: calls.append(a) or ('quiet_tail_found', 1.0))
    assert calls == [] and rows[-1]['detector'] == 'not_run' and rows[-1]['not_changed_because'] == 'duration_below_minimum'


def test_failed_detection_is_not_reported_as_no_quiet_interval(audio):
    d = doc([sentence(calm() + [word('ね', .96, 3.0)])])
    failed, _ = replay(d, audio, probe=probe_returning('detection_failed'))
    quiet, _ = replay(d, audio, probe=probe_returning('no_candidate_in_decoded_audio'))
    assert failed[-1]['detector'] == 'detection_failed' and failed[-1]['not_changed_because'] == 'detection_failed'
    assert quiet[-1]['detector'] == 'no_candidate_in_decoded_audio'


def test_default_probe_reports_an_undecodable_file_as_failed_detection(tmp_path):
    bad = tmp_path / 'bad.mp3'
    bad.write_bytes(b'not audio')
    assert default_probe(bad, 0.0, 2.0, 0.08) == ('detection_failed', None)


def test_small_shortening_is_a_stated_reason(audio):
    d = doc([sentence(calm() + [word('ね', .96, 3.0)])])
    rows, _ = replay(d, audio, probe=probe_returning('quiet_tail_found', 2.8))
    assert rows[-1]['suggested_end'] == '' and rows[-1]['not_changed_because'] == 'shortening_below_minimum'


def test_next_spoken_word_is_found_across_sentences_and_segments(audio):
    first = sentence(calm() + [word('ね', .96, 2.24), word('。', 2.24, 2.24)])
    second = sentence([word('ま', 2.24, 2.4), word('ず', 2.4, 2.5)], 'まず')
    third = sentence([word('は', 5.0, 5.2)], 'は')
    rows, _ = replay(doc([first, second], [third]), None, min_duration=1.0)
    ne = next(r for r in rows if r['word'] == 'ね')
    assert (ne['next_word'], ne['next_location'], ne['next_start_seconds'], ne['gap_to_next_seconds']) == ('ま', 'next_sentence', 2.24, 0.0)
    last_of_second = next(r for r in rows if r['word'] == 'ず' and r['scope'] == 'sentence_final')
    assert last_of_second['next_location'] == 'next_segment' and last_of_second['gap_to_next_seconds'] == 2.5


def test_mid_sentence_stretch_is_a_probe_the_default_rule_never_applies(audio):
    d = doc([sentence(calm() + [word('か', .96, 14.0), word('3', 14.0, 14.2), word('番', 14.2, 14.5)])])
    rows, _ = replay(d, audio, probe=probe_returning('quiet_tail_found', 1.5))
    probe = [r for r in rows if r['scope'] == 'mid_sentence']
    assert len(probe) == 1 and probe[0]['suggested_end'] == 1.5 and probe[0]['next_location'] == 'same_sentence'
    assert probe[0]['production_default_would_change'] is False


def test_without_audio_pre_audio_conditions_are_still_reported():
    rows, _ = replay(doc([sentence(calm() + [word('ね', .96, 2.24)])]), None, min_duration=1.0)
    assert rows[-1]['detector'] == 'audio_unavailable' and rows[-1]['not_changed_because'] == 'audio_unavailable'
    assert rows[-1]['experiment_would_change'] == 'unknown'


def _domain_segment(position, spans_per_sentence):
    sentences = []
    for spans in spans_per_sentence:
        words = tuple(Word(t, TimeRange(a, b)) for t, a, b in spans)
        sentences.append(Sentence(''.join(t for t, _, _ in spans), TimeRange(spans[0][1], spans[-1][2]), words=words))
    return Segment(position, ''.join(s.text for s in sentences), TimeRange(0, 99), tuple(sentences))


CASES = {
    'stretched final': [[('増や', 0, .4), ('し', .4, .55), ('て', .55, .7), ('す', .7, 12.0)]],
    'exact duration and ratio boundary': [[('あ', 0, .125), ('い', .125, .25), ('う', .25, .375), ('え', .375, 2.375)]],
    'just below duration': [[('あ', 0, .12), ('い', .12, .24), ('う', .24, .36), ('え', .36, 2.35)]],
    'no baseline (single word)': [[('す', 0, 12.0)]],
    'trailing punctuation after stretched word': [[('増や', 0, .4), ('し', .4, .55), ('す', .55, 9.0), ('。', 9.0, 9.0)]],
    'several sentences': [[('あ', 0, .2), ('い', .2, .4), ('う', .4, 6.0)], [('え', 6.0, 6.2), ('お', 6.2, 6.4)],
                          [('か', 7.0, .3 + 7.0), ('き', 7.3, 7.5), ('く', 7.5, 15.5)]],
}


@pytest.mark.parametrize('name', sorted(CASES))
@pytest.mark.parametrize('detected', [None, 0.9, 6.0])
def test_default_replay_decisions_equal_the_production_repairer(audio, name, detected):
    segment = _domain_segment(0, CASES[name])
    def end_detector(path, start, end, earliest_end=None):
        return None if detected is None else min(detected + start, end - .0)
    produced = AudioAlignmentTailRepairer(end_detector=end_detector).repair(audio, (segment,))
    document = doc([sentence([word(w.text, w.time_range.start_seconds, w.time_range.end_seconds) for w in s.words], s.text)
                    for s in segment.sentences])
    def probe(path, start, end, earliest_end):
        value = end_detector(path, start, end, earliest_end=earliest_end)
        return ('quiet_tail_found', value) if value is not None else ('no_candidate_in_decoded_audio', None)
    rows, _ = replay(document, audio, probe=probe)
    replayed = {(r['text'], r['word_index']): r['detected_end'] for r in rows if r['production_default_would_change']}
    real = {(d['text'], d['word_index']): d['repaired_end_seconds'] for d in produced.decisions}
    assert replayed.keys() == real.keys()
    for key in real:
        assert replayed[key] == pytest.approx(real[key], abs=1e-3)


def test_compare_decisions_reports_both_sides_and_end_differences():
    def row(text, index, change, detected):
        return {'segment': 0, 'text': text, 'word_index': index, 'start_seconds': 0.5, 'end_seconds': 9.0,
                'production_default_would_change': change, 'detected_end': detected}

    def decision(text, index, end):
        return {'segment_position': 0, 'text': text, 'word_index': index, 'original_start_seconds': 0.5,
                'original_end_seconds': 9.0, 'repaired_end_seconds': end}
    rows = [row('a', 1, True, 1.0), row('b', 2, True, 2.0), row('z', 3, False, '')]
    result = compare_decisions(rows, [decision('a', 1, 1.0), decision('b', 2, 2.5), decision('c', 4, 3.0)])
    assert result['matched'] == 1 and result['matched_but_end_differs'] == [[0, 'b', 2, 0.5, 9.0]]
    assert result['only_in_production'] == [[0, 'c', 4, 0.5, 9.0]] and result['only_in_replay'] == []


def _row(text, index, change, detected, start, end):
    return {'segment': 0, 'text': text, 'word_index': index, 'start_seconds': start, 'end_seconds': end,
            'production_default_would_change': change, 'detected_end': detected}


def _decision(text, index, start, end, repaired):
    return {'segment_position': 0, 'text': text, 'word_index': index, 'original_start_seconds': start,
            'original_end_seconds': end, 'repaired_end_seconds': repaired}


def test_repeated_sentences_with_the_same_word_index_are_matched_by_original_times():
    rows = [_row('はい', 1, True, 1.0, 0.5, 9.0), _row('はい', 1, True, 21.0, 20.5, 29.0)]
    decisions = [_decision('はい', 1, 0.5, 9.0, 1.0), _decision('はい', 1, 20.5, 29.0, 21.0)]
    result = compare_decisions(rows, decisions)
    assert result['matched'] == 2 and not result['ambiguous_keys']


def test_a_key_that_still_repeats_is_reported_ambiguous_and_blocks_a_match():
    rows = [_row('はい', 1, True, 1.0, 0.5, 9.0), _row('はい', 1, True, 1.0, 0.5, 9.0)]
    decisions = [_decision('はい', 1, 0.5, 9.0, 1.0)]
    result = compare_decisions(rows, decisions)
    assert result['ambiguous_keys'] == [[0, 'はい', 1, 0.5, 9.0]] and result['matched'] == 0
    assert comparison_status(result, [{'status': 'pass'}]) == 'not_verified'


def test_unchecked_audio_is_never_counted_as_agreement_even_when_both_sides_are_empty():
    rows = [_row('す', 2, 'unknown', '', 0.5, 9.0)]
    result = compare_decisions(rows, [])
    assert result['unchecked_candidates'] == [[0, 'す', 2, 0.5, 9.0]]
    assert comparison_status(result, [{'status': 'pass'}]) == 'not_verified'
    empty = compare_decisions([], [])
    assert comparison_status(empty, [{'status': 'pass'}]) == 'match'
    assert comparison_status(empty, [{'status': 'unknown'}]) == 'not_verified'
    assert comparison_status(compare_decisions([_row('a', 1, True, 1.0, 0.5, 9.0)], []), [{'status': 'pass'}]) == 'mismatch'


def _artifact(stage, document, **extra):
    return {'stage': stage, 'status': 'succeeded', 'run_name': 'r1', 'source_path': 'input/a.mp3',
            'context': {'document': document}, **extra}


def test_provenance_checks_catch_a_different_run_a_wrong_stage_or_a_foreign_input():
    d = doc([sentence([word('あ', 0, 1), word('い', 1, 2)])])
    good = check_provenance(_artifact('question-punctuation-candidates', d), _artifact('alignment-tail-repair', d))
    assert {c['status'] for c in good} == {'pass'}
    other_run = _artifact('question-punctuation-candidates', d)
    other_run['run_name'] = 'r2'
    assert {c['name']: c['status'] for c in check_provenance(other_run, _artifact('alignment-tail-repair', d))}['same_run_name'] == 'fail'
    wrong_stage = {c['name']: c['status'] for c in check_provenance(
        _artifact('x', d), _artifact('subtitle-builder', d))}
    assert wrong_stage['repair_artifact_is_alignment_tail_repair'] == 'fail'
    failed = _artifact('x', d)
    failed['status'] = 'failed'
    assert {c['name']: c['status'] for c in check_provenance(failed, _artifact('alignment-tail-repair', d))}['input_stage_succeeded'] == 'fail'
    foreign = doc([sentence([word('あ', 0, 1)], 'あ')])
    lineage = {c['name']: c['status'] for c in check_provenance(
        _artifact('x', foreign), _artifact('alignment-tail-repair', d))}
    assert lineage['input_words_plus_decisions_equal_repair_output'] == 'fail'
    missing = _artifact('x', d)
    del missing['source_path']
    names = {c['name']: c['status'] for c in check_provenance(missing, _artifact('alignment-tail-repair', d), Path('other.mp3'))}
    assert names['same_source_path'] == 'unknown' and names['audio_file_name_matches_run_source'] == 'unknown'


LINEAGE = 'input_words_plus_decisions_equal_repair_output'


def _status(input_doc, output_doc, decisions=(), input_stage='question-punctuation-candidates'):
    checks = check_provenance(_artifact(input_stage, input_doc), _artifact('alignment-tail-repair', output_doc),
                              None, decisions)
    return {c['name']: c for c in checks}


def _real_sentence(end=12.0, learning=None):
    words = [word('増や', 0, .4), word('し', .4, .55), word('て', .55, .7), word('す', .7, end), word('。', end, end)]
    return {'text': '増やして。', 'words': words, 'time_range': {'start_seconds': 0, 'end_seconds': end},
            'learning_words': [{'text': '増やす'}] if learning is None else learning}


def test_lineage_rejects_a_changed_word_text_or_time_even_with_no_repair_decisions():
    base = doc([_real_sentence()])
    assert _status(base, base)[LINEAGE]['status'] == 'pass'
    for index, change in ((1, {'text': 'し'}), (1, {'time_range': {'start_seconds': .41, 'end_seconds': .55}})):
        tampered = doc([_real_sentence()])
        tampered['segments'][0]['sentences'][0]['words'][index].update(change if 'text' not in change else {'text': 'ず'})
        assert _status(base, tampered)[LINEAGE]['status'] == 'fail'
    ranged = doc([_real_sentence()])
    ranged['segments'][0]['sentences'][0]['time_range']['start_seconds'] = 0.2
    assert _status(base, ranged)[LINEAGE]['status'] == 'fail'
    learning = doc([_real_sentence(learning=[])])
    assert _status(base, learning)[LINEAGE]['status'] == 'fail'


def _repaired_output(repaired_end=.9):
    sentence = _real_sentence(repaired_end, learning=[])
    sentence['words'][3] = word('す', .7, repaired_end)
    sentence['words'][4] = word('。', repaired_end, repaired_end)
    return doc([sentence])


def _decision_for(repaired_end=.9, **overrides):
    return {'segment_position': 0, 'text': '増やして。', 'word_index': 3, 'original_start_seconds': .7,
            'original_end_seconds': 12.0, 'repaired_end_seconds': repaired_end, **overrides}


def test_lineage_accepts_the_exact_effect_of_a_recorded_repair_and_rejects_anything_else():
    base = doc([_real_sentence()])
    assert _status(base, _repaired_output(), [_decision_for()])[LINEAGE]['status'] == 'pass'
    assert _status(base, _repaired_output(), [])[LINEAGE]['status'] == 'fail'          # change without a decision
    assert _status(base, base, [_decision_for()])[LINEAGE]['status'] == 'fail'          # decision without a change
    assert _status(base, _repaired_output(1.1), [_decision_for()])[LINEAGE]['status'] == 'fail'   # wrong end
    assert _status(base, _repaired_output(), [_decision_for(original_end_seconds=11.0)])[LINEAGE]['status'] == 'fail'
    assert _status(base, _repaired_output(), [_decision_for(word_index=9)])[LINEAGE]['status'] == 'fail'
    ghost = _decision_for(text='別の文。')
    assert _status(base, _repaired_output(), [_decision_for(), ghost])[LINEAGE]['status'] == 'fail'
    uncleared = _repaired_output()
    uncleared['segments'][0]['sentences'][0]['learning_words'] = [{'text': '増やす'}]
    assert _status(base, uncleared, [_decision_for()])[LINEAGE]['status'] == 'fail'


def _hai(offset, end):
    words = [word('は', offset, offset + .1), word('い', offset + .1, end)]
    return {'text': 'はい', 'words': words, 'time_range': {'start_seconds': offset, 'end_seconds': end},
            'learning_words': []}


def _hai_repaired(offset, repaired_end):
    words = [word('は', offset, offset + .1), word('い', offset + .1, repaired_end)]
    return {'text': 'はい', 'words': words, 'time_range': {'start_seconds': offset, 'end_seconds': repaired_end},
            'learning_words': []}


def _hai_decision(offset, end, repaired_end):
    return {'segment_position': 0, 'text': 'はい', 'word_index': 1, 'original_start_seconds': offset + .1,
            'original_end_seconds': end, 'repaired_end_seconds': repaired_end}


def test_lineage_tells_identical_repeated_sentences_apart_by_original_times():
    base = doc([_hai(0, 9.0), _hai(20, 29.0)])
    output = doc([_hai_repaired(0, 1.0), _hai_repaired(20, 21.0)])
    decisions = [_hai_decision(0, 9.0, 1.0), _hai_decision(20, 29.0, 21.0)]
    assert _status(base, output, decisions)[LINEAGE]['status'] == 'pass'
    one_only = doc([_hai_repaired(0, 1.0), _hai(20, 29.0)])
    assert _status(base, one_only, decisions[:1])[LINEAGE]['status'] == 'pass'
    assert _status(base, one_only, decisions)[LINEAGE]['status'] == 'fail'   # second decision has no matching change
    swapped = [_hai_decision(0, 9.0, 21.0), _hai_decision(20, 29.0, 1.0)]
    assert _status(base, output, swapped)[LINEAGE]['status'] == 'fail'


def test_lineage_reports_identical_sentences_it_cannot_tell_apart_as_ambiguous():
    base = doc([_hai(0, 9.0), _hai(0, 9.0)])             # same words, same times twice
    output = doc([_hai_repaired(0, 1.0), _hai_repaired(0, 1.0)])
    result = _status(base, output, [_hai_decision(0, 9.0, 1.0)])[LINEAGE]
    assert result['status'] == 'fail' and 'ambiguous' in result['detail']
    twice = _status(base, output, [_hai_decision(0, 9.0, 1.0), _hai_decision(0, 9.0, 1.0)])[LINEAGE]
    assert twice['status'] == 'fail' and 'ambiguous' in twice['detail']


def test_cli_matches_a_run_that_repaired_two_identical_sentences(tmp_path, audio, monkeypatch):
    monkeypatch.setattr(replay_module, 'default_probe', lambda path, start, end, earliest: ('quiet_tail_found', start + .5))
    base = doc([_hai(0, 9.0), _hai(20, 29.0)])
    output = doc([_hai_repaired(0, .6), _hai_repaired(20, 20.6)])
    artifact, decisions = tmp_path / 's.json', tmp_path / 'd.json'
    artifact.write_text(json.dumps(_artifact('question-punctuation-candidates', base)), encoding='utf-8')
    decisions.write_text(json.dumps(_artifact('alignment-tail-repair', output, data={'decisions': [
        _hai_decision(0, 9.0, .6), _hai_decision(20, 29.0, 20.6)]})), encoding='utf-8')
    main([str(artifact), '--audio', str(audio), '--production-decisions', str(decisions),
          '--output-csv', str(tmp_path / 'o.csv'), '--output-summary', str(tmp_path / 'o.json')])
    comparison = json.loads((tmp_path / 'o.json').read_text(encoding='utf-8'))['production_comparison']
    assert comparison['status'] == 'match' and comparison['matched'] == 2, comparison


def test_input_stage_name_is_checked_and_audio_check_is_only_a_file_name_comparison():
    base = doc([_real_sentence()])
    assert _status(base, base)['input_stage_precedes_repair']['status'] == 'pass'
    assert _status(base, base, input_stage='word-normalization')['input_stage_precedes_repair']['status'] == 'fail'
    assert _status(base, base, input_stage='something-new')['input_stage_precedes_repair']['status'] == 'unknown'
    named = {c['name']: c for c in check_provenance(_artifact('question-punctuation-candidates', base),
                                                    _artifact('alignment-tail-repair', base), Path('a.mp3'))}
    assert 'content is not compared' in named['audio_file_name_matches_run_source']['detail']


def test_cli_with_no_decisions_on_either_side_does_not_match_a_different_run(tmp_path, audio):
    base = doc([_real_sentence()])
    other = doc([_real_sentence()])
    other['segments'][0]['sentences'][0]['words'][0]['time_range']['start_seconds'] = 0.05
    artifact, decisions = tmp_path / 's.json', tmp_path / 'd.json'
    artifact.write_text(json.dumps(_artifact('question-punctuation-candidates', base)), encoding='utf-8')
    decisions.write_text(json.dumps(_artifact('alignment-tail-repair', other, data={'decisions': []})), encoding='utf-8')
    main([str(artifact), '--audio', str(audio), '--production-decisions', str(decisions),
          '--output-csv', str(tmp_path / 'o.csv'), '--output-summary', str(tmp_path / 'o.json')])
    comparison = json.loads((tmp_path / 'o.json').read_text(encoding='utf-8'))['production_comparison']
    assert comparison['status'] == 'not_verified'


def test_mid_sentence_rows_are_labelled_as_probes(audio):
    d = doc([sentence(calm() + [word('か', .96, 14.0), word('3', 14.0, 14.2), word('番', 14.2, 14.5)])])
    rows, _ = replay(d, audio, probe=probe_returning('quiet_tail_found', 1.5))
    assert {r['scope']: r['interpretation'] for r in rows}['mid_sentence'].startswith('probe_only')
    assert {r['scope']: r['interpretation'] for r in rows}['sentence_final'] == 'production_rule_candidate'


def test_failed_detection_makes_the_default_verdict_unknown_not_false(audio):
    d = doc([sentence(calm() + [word('す', .96, 12.0)])])
    rows, counts = replay(d, audio, probe=probe_returning('detection_failed'))
    assert rows[-1]['production_default_would_change'] == 'unknown' and counts['candidates_with_unchecked_audio'] == 1
    rows, _ = replay(d, audio, probe=probe_returning('no_candidate_in_decoded_audio'))
    assert rows[-1]['production_default_would_change'] is False


def test_stage_fingerprint_changes_when_a_decision_helper_or_the_detector_changes(monkeypatch):
    from jp_learning_platform.infrastructure import alignment_tail_repairer as module, short_response_timing
    from jp_learning_platform.workflow.subtitle_pipeline_runner import _stable_configuration
    repairer = module.AudioAlignmentTailRepairer()
    base = json.dumps(_stable_configuration(repairer), sort_keys=True)
    assert 'alignment-tail-v1:' in base
    monkeypatch.setattr(module, 'MIN_SHORTENING_SECONDS', .5)
    assert json.dumps(_stable_configuration(repairer), sort_keys=True) != base
    monkeypatch.undo()

    def accepts_detected_end(start, end, detected, minimum_shortening=.4):
        return True
    monkeypatch.setattr(module, 'accepts_detected_end', accepts_detected_end)
    assert json.dumps(_stable_configuration(repairer), sort_keys=True) != base
    monkeypatch.undo()

    def quiet_tail_end(samples, start, end, earliest_end=None):
        return None
    monkeypatch.setattr(short_response_timing, 'quiet_tail_end', quiet_tail_end)
    assert json.dumps(_stable_configuration(repairer), sort_keys=True) != base


def test_cli_compares_with_production_decisions_and_validates_inputs(tmp_path, audio, monkeypatch):
    monkeypatch.setattr(replay_module, 'default_probe', probe_returning('quiet_tail_found', .9 + 0.0))
    d = doc([sentence([word('増や', 0, .4), word('し', .4, .55), word('す', .55, 12.0)], '増やす')])
    repaired = doc([sentence([word('増や', 0, .4), word('し', .4, .55), word('す', .55, .9)], '増やす')])
    artifact = tmp_path / 's.json'
    artifact.write_text(json.dumps(_artifact('question-punctuation-candidates', d)), encoding='utf-8')
    decisions = tmp_path / 'd.json'
    decisions.write_text(json.dumps(_artifact('alignment-tail-repair', repaired, data={'decisions': [
        {'segment_position': 0, 'text': '増やす', 'word_index': 2, 'original_start_seconds': .55,
         'original_end_seconds': 12.0, 'repaired_end_seconds': .9}]})), encoding='utf-8')
    out, summary = tmp_path / 'o.csv', tmp_path / 'o.json'
    assert main([str(artifact), '--audio', str(audio), '--production-decisions', str(decisions),
                 '--output-csv', str(out), '--output-summary', str(summary)]) == 0
    result = json.loads(summary.read_text(encoding='utf-8'))
    comparison = result['production_comparison']
    assert comparison['matched'] == 1 and comparison['status'] == 'match'
    assert result['provenance']['decisions_sha256'] and result['provenance']['run_name'] == 'r1'
    with out.open(encoding='utf-8-sig', newline='') as file:
        assert list(csv.DictReader(file))[-1]['production_default_would_change'] == 'True'
    with pytest.raises(SystemExit):   # refuses overwrite
        main([str(artifact), '--output-csv', str(out), '--output-summary', str(tmp_path / 'z.json')])
    with pytest.raises(SystemExit):   # comparison needs audio
        main([str(artifact), '--production-decisions', str(decisions), '--output-csv', str(tmp_path / 'p.csv'),
              '--output-summary', str(tmp_path / 'p.json')])
    bad = tmp_path / 'b.json'
    bad.write_text('{}', encoding='utf-8')
    with pytest.raises(SystemExit):
        main([str(bad), '--output-csv', str(tmp_path / 'q.csv'), '--output-summary', str(tmp_path / 'q.json')])


def test_cli_does_not_report_a_match_when_the_audio_check_failed(tmp_path, audio, monkeypatch):
    monkeypatch.setattr(replay_module, 'default_probe', probe_returning('detection_failed'))
    d = doc([sentence([word('増や', 0, .4), word('し', .4, .55), word('す', .55, 12.0)], '増やす')])
    artifact, decisions = tmp_path / 's.json', tmp_path / 'd.json'
    artifact.write_text(json.dumps(_artifact('question-punctuation-candidates', d)), encoding='utf-8')
    decisions.write_text(json.dumps(_artifact('alignment-tail-repair', d, data={'decisions': []})), encoding='utf-8')
    main([str(artifact), '--audio', str(audio), '--production-decisions', str(decisions),
          '--output-csv', str(tmp_path / 'o.csv'), '--output-summary', str(tmp_path / 'o.json')])
    comparison = json.loads((tmp_path / 'o.json').read_text(encoding='utf-8'))['production_comparison']
    assert comparison['status'] == 'not_verified' and len(comparison['unchecked_candidates']) == 1
