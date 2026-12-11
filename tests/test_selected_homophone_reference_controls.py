from copy import deepcopy
import pytest
from experiments.audit_accepted_homophones import compare_selected_reference


def row(text='この分析方法は面白いです', original='方法', selected='法法'):
    lo=text.index(original)
    return {'original_sentence':text,'target_start':lo,'target_end':lo+len(original),
            'original':original,'selected':selected,'accepted':True,'applied':False}


def check(r,reference):
    return compare_selected_reference([r],reference)[0]['reference_control']


def test_original_reference_agreement_keeps_actual_application_separate():
    r=row();before=deepcopy(r)
    control=check(r,'男：この分析方法は、面白いです。')
    assert control['status']=='reference_supports_source_candidate'
    assert control['counterexample_candidate']
    assert control['source_evidence'][0]['reference_target']=='方法'
    assert r==before and r['applied'] is False


def test_selected_reference_support_is_not_a_counterexample():
    c=check(row(),'この分析法法は面白いです')
    assert c['status']=='reference_supports_selected_candidate'
    assert not c['counterexample_candidate']


def test_repeated_context_is_ambiguous_not_unique_original_support():
    c=check(row(),'この分析方法は面白いです\nこの分析方法は面白いです')
    assert c['status']=='ambiguous_reference_context'
    assert c['source_evidence'][0]['context_occurrences']==2


def test_both_contexts_present_are_not_called_original_only():
    c=check(row(),'この分析方法は面白いです\nこの分析法法は面白いです')
    assert c['status']=='both_forms_have_reference_contexts'
    assert not c['counterexample_candidate']


def test_target_word_alone_does_not_locate_the_reference_position():
    assert check(row(),'方法') ['status']=='unresolved_reference_mapping'


def test_wrong_left_context_does_not_use_target_and_right_tail_only():
    assert check(row(),'別の説明方法は面白いです')['status']=='unresolved_reference_mapping'


def test_actual_sentence_edge_can_use_one_side_context():
    c=check(row('方法は面白いです'),'方法は面白いです')
    assert c['status']=='reference_supports_source_candidate'


def test_orthographic_change_remains_candidate_not_verified_error():
    c=check(row('これを引き受けるか迷います','引き受ける','引きうける'),'これを引き受けるか迷います')
    assert c['status']=='reference_supports_source_candidate'
    assert 'not an ASR error' in c['meaning']


def test_unrelated_prefix_difference_can_retain_two_sided_unique_local_context():
    c=check(row('聞いたけどこの分析方法は面白いです'),'知ったけどこの分析方法は面白いです')
    assert c['status']=='reference_supports_source_candidate'


def test_length_changing_selected_form_retains_original_coordinates():
    c=check(row('この資料をTシャツに印刷します','Tシャツ','ティーシャツ'),'この資料をティーシャツに印刷します')
    assert c['status']=='reference_supports_selected_candidate'
    assert c['selected_evidence'][0]['reference_target']=='ティーシャツ'


def test_malformed_source_range_fails_instead_of_matching_other_position():
    r=row();r['target_start']+=1
    with pytest.raises(ValueError,match='range mismatch'):check(r,'この分析方法は面白いです')


def test_normalization_only_difference_is_not_a_reference_counterexample():
    c=check(row('この数字は１です','１','1'),'この数字は1です')
    assert c['status']=='normalized_equivalent_strings'
    assert not c['counterexample_candidate']


def test_missing_reference_does_not_become_candidate_rejection():
    c=check(row(),'')
    assert c['status']=='unresolved_reference_mapping'
    assert not c['counterexample_candidate']
