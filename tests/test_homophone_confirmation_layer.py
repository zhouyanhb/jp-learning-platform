from copy import deepcopy
import pytest
from jp_learning_platform.homophone_confirmation_layer import attach_confirmations


def fixture():
    sentence = '出たお金かもね'
    source = {'context': {'document': {'segments': [{'position': 29, 'sentences': [{'text': sentence}]}]}}}
    row = {'segment': 29, 'sentence_index': 0, 'start_char': 2, 'source_sentence': sentence,
           'target_surface': 'お金', 'candidate': 'おかげ'}
    record = {'id': 'r', 'input_artifact_sha256': 'a'*64, 'segment_position': 29, 'sentence_index': 0,
              'target_start': 2, 'target_end': 4, 'source_sentence': sentence, 'original_text': 'お金',
              'confirmed_text': 'おかげ', 'confirmation_scope': 'wording',
              'evidence': {'source': 'saved-user-record.md', 'quote': '确认，按「おかげ」修正'}}
    return source, row, {'schema_version': 1, 'records': [record]}


def run(catalog=None, source=None, row=None):
    s,r,c=fixture()
    return attach_confirmations([row or r], {'near_reading_rows':[row or r]}, source or s, 'a'*64, catalog or c)


def test_exact_binding_adds_evidence_without_mutating_input_or_production_fields():
    source,row,catalog=fixture();before=deepcopy((source,row,catalog))
    rows,summary=attach_confirmations([row],{'near_reading_rows':[row]},source,'a'*64,catalog)
    assert (source,row,catalog)==before
    assert rows[0]['confirmation']['status']=='supports_reference_candidate'
    assert summary['near_reading_rows'][0]['confirmation']==rows[0]['confirmation']
    assert summary['confirmation_layer']['record_statuses'][0]['status']=='attached_to_listed_difference'
    assert rows[0]['target_surface']=='お金' and 'applied' not in rows[0]


@pytest.mark.parametrize('value,state',[('お金','supports_source'),('別の語','supports_neither')])
def test_source_or_third_word_confirmation_is_not_candidate_approval(value,state):
    _,_,c=fixture();c['records'][0]['confirmed_text']=value
    assert run(c)[0][0]['confirmation']['status']==state


@pytest.mark.parametrize('change,status',[
    ({'input_artifact_sha256':'b'*64},'different_input_artifact'),
    ({'segment_position':3},'source_location_not_unique_or_missing'),
    ({'sentence_index':1},'source_location_not_unique_or_missing'),
    ({'source_sentence':'見たお金かもね'},'source_text_mismatch'),
    ({'confirmation_scope':'reading_only'},'not_text_confirmation'),
    ({'confirmation_scope':'timing'},'not_text_confirmation'),
])
def test_unverified_identity_or_nontext_scope_is_not_attached(change,status):
    _,_,c=fixture();c['records'][0].update(change)
    rows,summary=run(c)
    assert rows[0]['confirmation']['status']=='not_connected'
    assert summary['confirmation_layer']['record_statuses'][0]['status']==status


def test_conflicting_evidence_stays_conflicting():
    _,_,c=fixture();other=deepcopy(c['records'][0]);other.update(id='other',confirmed_text='お金');c['records'].append(other)
    assert run(c)[0][0]['confirmation']['status']=='conflicting_confirmations'


def test_known_confirmation_with_no_listed_difference_is_retained():
    source,row,catalog=fixture()
    _,summary=attach_confirmations([],{'near_reading_rows':[]},source,'a'*64,catalog)
    assert summary['confirmation_layer']['record_statuses'][0]['status']=='validated_source_no_listed_difference'


def test_overlapping_range_is_not_exact_confirmation():
    _,row,_=fixture();row.update(start_char=3,target_surface='金')
    assert run(row=row)[0][0]['confirmation']['status']=='not_connected'


@pytest.mark.parametrize('field,value',[('target_start',-1),('target_end',99),('original_text','別語'),
                                        ('confirmation_scope','unknown'),('evidence',{}),('input_artifact_sha256','')])
def test_malformed_records_are_rejected(field,value):
    _,_,c=fixture();c['records'][0][field]=value
    with pytest.raises(ValueError):run(c)


def test_ambiguous_source_position_is_not_attached():
    source,_,_=fixture();source['context']['document']['segments']*=2
    rows,summary=run(source=source)
    assert rows[0]['confirmation']['status']=='not_connected'
    assert summary['confirmation_layer']['record_statuses'][0]['status']=='source_location_not_unique_or_missing'


def test_existing_cli_can_attach_catalog_and_serialize_confirmation(tmp_path, monkeypatch):
    import json
    import hashlib
    from jp_learning_platform import homophone_reference_diff as module
    from jp_learning_platform.infrastructure import homophone_resolver
    from test_homophone_reference_diff import FakeAnalyzer, lookup
    monkeypatch.setattr(homophone_resolver, 'SudachiReadingAnalyzer', FakeAnalyzer)
    monkeypatch.setattr(module, '_sudachi_dictionary_readings', lambda: lookup)
    def artifact(stage):
        return {'run_name':'r','source_path':'a.wav','status':'succeeded','stage':stage,
                'context':{'document':{'segments':[{'position':0,'sentences':[{'text':'席を開けて'}]}]}},
                'data':{'application_mode':'review_only','decisions':[]}}
    a,b,ref=tmp_path/'02.json',tmp_path/'04.json',tmp_path/'ref.md'
    a.write_text(json.dumps(artifact('whisperx-alignment')))
    b.write_text(json.dumps(artifact('homophone-resolution')))
    ref.write_text('席を空けて')
    _,_,catalog=fixture();r=catalog['records'][0]
    r.update(input_artifact_sha256=hashlib.sha256(a.read_bytes()).hexdigest(),segment_position=0,
             source_sentence='席を開けて',original_text='開け',confirmed_text='空け')
    c=tmp_path/'confirmations.json';c.write_text(json.dumps(catalog))
    output,summary=tmp_path/'rows.csv',tmp_path/'summary.json'
    assert module.main([str(a),str(b),str(ref),'--output-csv',str(output),'--output-summary',str(summary),
                        '--confirmations',str(c)])==0
    assert 'supports_reference_candidate' in output.read_text(encoding='utf-8-sig')
    assert json.loads(summary.read_text())['confirmation_layer']['catalog_sha256']==hashlib.sha256(c.read_bytes()).hexdigest()
    assert json.loads(b.read_text())['context']['document']['segments'][0]['sentences'][0]['text']=='席を開けて'


def test_policy_selected_candidate_is_not_called_a_reference_candidate():
    source,row,catalog=fixture()
    rows,summary=attach_confirmations([row],{},source,'a'*64,catalog,candidate_role='policy_selected')
    assert rows[0]['confirmation']['status']=='supports_policy_selected_candidate'
    assert summary['confirmation_layer']['candidate_role']=='policy_selected'
    with pytest.raises(ValueError,match='candidate_role'):
        attach_confirmations([row],{},source,'a'*64,catalog,candidate_role='unknown')
