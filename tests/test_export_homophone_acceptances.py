import pytest
from experiments.export_homophone_acceptances import check_provenance, export


def artifact(text, **decision):
    base = {'accepted': True, 'segment_position': 0, 'sentence_index': 0, 'original_text': '前年',
            'selected_text': '全年', 'reading': 'ぜんねん', 'reason': 'accepted_same_reading_context',
            'original_score': 1e-5, 'selected_score': 2e-3, 'score_ratio': 200., 'asr_confidence': .889,
            'candidates': [{'text': '全年', 'score': 2e-3, 'reading': 'ぜんねん'}],
            'target_start': 0, 'target_end': 2, 'dependency_reason': None, 'dependency_evidence': []}
    return {'stage': 'homophone-resolution',
            'context': {'document': {'segments': [{'sentences': [{'text': text}]}]}},
            'data': {'decisions': [{**base, **decision}, {**base, 'accepted': False, 'reason': 'candidate_score_too_low'}]}}


def test_every_accepted_replacement_keeps_its_evidence_and_rejections_are_only_counted():
    records, reasons = export(artifact('全年のデータ'), aligned=artifact('前年のデータ'))
    assert len(records) == 1 and reasons == {'accepted_same_reading_context': 1, 'candidate_score_too_low': 1}
    record = records[0]
    assert (record['sentence_before'], record['sentence_after']) == ('前年のデータ', '全年のデータ')
    assert record['target_matches_before'] and record['target_matches_after']
    assert record['candidates'][0]['text'] == '全年' and record['dependency_evidence_in_decision'] is False
    assert record['asr_confidence_margin_below_high_threshold'] == pytest.approx(.011)


def test_target_mismatch_is_reported_not_hidden():
    record = export(artifact('全年のデータ', target_start=1, target_end=3), aligned=artifact('前年のデータ'))[0][0]
    assert record['target_matches_before'] is False and record['target_matches_after'] is False


def test_downstream_reports_whether_the_replaced_surface_reached_a_learning_word():
    final = {'segments': [{'sentences': [{'text': '全年のデータ', 'words': [{'text': '全年', 'confidence': .889}]}]}]}
    assert export(artifact('全年のデータ'), final=final)[0][0]['downstream'] == {
        'status': 'unique_text_match', 'final_sentence_matches': 1, 'surface_is_a_word_in_every_match': True, 'surface_word_confidences': [.889]}
    assert export(artifact('全年のデータ'), final={'segments': []})[0][0]['downstream']['final_sentence_matches'] == 0


def test_other_artifacts_are_rejected():
    with pytest.raises(ValueError):
        export({'stage': 'whisper'})


def test_repeated_or_missing_sentence_text_is_not_reported_as_a_unique_downstream_result():
    sentence = {'text': '全年のデータ', 'words': [{'text': '全年', 'confidence': .889}]}
    final = {'segments': [{'sentences': [sentence, sentence]}]}
    assert export(artifact('全年のデータ'), final=final)[0][0]['downstream']['status'] == 'ambiguous_repeated_text'
    assert export(artifact('全年のデータ'), final={'segments': []})[0][0]['downstream']['status'] == 'not_found'


def aligned_like(text, **fields):
    value = artifact(text)
    value.update(stage='whisperx-alignment', run_name='r', source_path='a.mp3')
    value.update(fields)
    return value


def test_provenance_checks_run_identity_and_that_replacements_explain_every_difference():
    homophone = {**artifact('全年のデータ'), 'run_name': 'r', 'source_path': 'a.mp3'}
    assert check_provenance(homophone, aligned_like('前年のデータ'))['aligned_artifact'] == 'identity_and_text_consistent'
    assert check_provenance(homophone, aligned_like('前年のデータ', run_name='other'))['aligned_artifact'] == 'not_proven'
    assert check_provenance(homophone, aligned_like('前年のデータです'))['aligned_artifact'] == 'not_proven'
    final = {'source_path': 'a.mp3'}
    assert check_provenance(homophone, final=final)['final_json'] == 'same_source_path_run_link_not_proven'
    assert check_provenance(homophone, final={'source_path': 'b.mp3'})['final_json'] == 'not_proven'


def two_replacements(text):
    first = {'accepted': True, 'segment_position': 0, 'sentence_index': 0, 'original_text': '前年', 'selected_text': '全年',
             'reading': 'a', 'reason': 'r', 'original_score': 1., 'selected_score': 2., 'score_ratio': 2.,
             'asr_confidence': .5, 'candidates': [], 'target_start': 0, 'target_end': 2}
    second = {**first, 'original_text': '読ん', 'selected_text': '呼びだ', 'target_start': 4, 'target_end': 6}
    return {'stage': 'homophone-resolution', 'run_name': 'r', 'source_path': 'a.mp3',
            'context': {'document': {'segments': [{'sentences': [{'text': text}]}]}},
            'data': {'decisions': [second, first]}}


def test_several_replacements_in_one_sentence_are_all_rebuilt_and_each_target_is_checked():
    homophone = two_replacements('全年のに呼びだ')
    aligned = {**two_replacements('前年のに読ん'), 'stage': 'whisperx-alignment'}
    assert check_provenance(homophone, aligned)['aligned_artifact'] == 'identity_and_text_consistent'
    records = export(homophone, aligned)[0]
    assert len(records) == 2 and all(r['target_matches_before'] and r['target_matches_after'] for r in records)
    unexplained = {**two_replacements('前年のに読み'), 'stage': 'whisperx-alignment'}
    assert check_provenance(homophone, unexplained)['aligned_artifact'] == 'not_proven'


def test_overlapping_replacements_are_reported_as_not_proven():
    homophone = two_replacements('全年のに呼びだ')
    homophone['data']['decisions'][0]['target_start'] = 1
    aligned = {**two_replacements('前年のに読ん'), 'stage': 'whisperx-alignment'}
    result = check_provenance(homophone, aligned)
    assert result['aligned_artifact'] == 'not_proven' and 'overlapping' in result['problems'][0]


def test_missing_identity_fields_are_not_treated_as_equal():
    homophone = {**artifact('全年のデータ')}
    aligned = aligned_like('前年のデータ')
    assert check_provenance(homophone, aligned)['aligned_artifact'] == 'not_proven'
    homophone = {**artifact('全年のデータ'), 'run_name': 'r', 'source_path': 'a.mp3'}
    for field in ('run_name', 'source_path'):
        missing = {k: v for k, v in aligned_like('前年のデータ').items() if k != field}
        assert check_provenance(homophone, missing)['aligned_artifact'] == 'not_proven'
    assert check_provenance(homophone, final={})['final_json'] == 'not_proven'
