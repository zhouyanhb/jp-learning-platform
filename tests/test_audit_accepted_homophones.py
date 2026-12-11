import json
from pathlib import Path
import pytest
from experiments.audit_accepted_homophones import inventory


def artifacts(tmp_path):
    sentence={'text':'試験 懲戒 N2','time_range':{'start_seconds':0.,'end_seconds':2.}}
    document={'segments':[{'position':0,'sentences':[sentence]}]}
    before={'status':'succeeded','stage':'whisperx-alignment','run_name':'one','source_path':'x.mp3','context':{'document':document}}
    after={'status':'succeeded','stage':'homophone-resolution','run_name':'one','source_path':'x.mp3',
           'context':{'document':{'segments':[{'position':0,'sentences':[{'text':'試験 聴解 N2'}]}]}},
           'data':{'decisions':[{'accepted':True,'segment_position':0,'sentence_index':0,'target_start':3,'target_end':5,
                                 'original_text':'懲戒','selected_text':'聴解','reason':'accepted'}]}}
    a=tmp_path/'before.json';b=tmp_path/'after.json';a.write_text(json.dumps(before));b.write_text(json.dumps(after));return a,b,before,after


def test_preserves_source_whitespace_and_actual_output(tmp_path):
    a,b,_,_=artifacts(tmp_path);rows,meta=inventory(a,b)
    assert rows[0]['expected_replacement_context']=='試験 聴解 N2'
    assert rows[0]['actual_output_sentence']=='試験 聴解 N2'
    assert meta['accepted_count']==1


def test_different_run_is_rejected(tmp_path):
    a,b,_,after=artifacts(tmp_path);after['run_name']='other';b.write_text(json.dumps(after))
    with pytest.raises(ValueError,match='same saved run'):inventory(a,b)


def test_wrong_target_is_not_silently_attributed(tmp_path):
    a,b,_,after=artifacts(tmp_path);after['data']['decisions'][0]['target_start']=2;b.write_text(json.dumps(after))
    with pytest.raises(ValueError,match='does not match'):inventory(a,b)


def test_missing_run_identity_is_not_accepted(tmp_path):
    a,b,before,after=artifacts(tmp_path);before['run_name']=None;after['run_name']=None
    a.write_text(json.dumps(before));b.write_text(json.dumps(after))
    with pytest.raises(ValueError,match='same saved run'):inventory(a,b)


def test_negative_offsets_are_not_valid(tmp_path):
    a,b,_,after=artifacts(tmp_path);after['data']['decisions'][0]['target_start']=-1;b.write_text(json.dumps(after))
    with pytest.raises(ValueError,match='Invalid decision target offsets'):inventory(a,b)
