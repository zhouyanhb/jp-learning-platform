"""Candidate evidence tests; these do not certify acoustic correctness."""
from copy import deepcopy
import pytest
from experiments.replay_subtitle_tail_boundaries import aligned_edges, assess


def case():
    return dict(left={'end_seconds':10.0}, right={'end_seconds':13.0},
                final_word_start=9.0, windows=[{'window':[5.,14.]},{'window':[4.65,14.35]}])


def observations(end=9.7):
    return [dict(left_end=end,right_start=10.4),dict(left_end=end+.01,right_start=10.41)]


@pytest.mark.parametrize('end,direction',[(9.7,'shorten'),(10.5,'extend')])
def test_same_method_qualifies_both_directions_without_a_fixed_padding(end,direction):
    rows=observations(end)
    if direction=='extend':
        rows=[dict(left_end=end,right_start=11.4),dict(left_end=end+.01,right_start=11.41)]
    result=assess(case(),rows,lambda t: t!=10.)
    assert result['status']=='candidate_pending_listening'
    assert result['direction']==direction
    assert result['candidate_end']==pytest.approx(end+.01)


@pytest.mark.parametrize('mode,reason',[
 ('missing','missing_or_unmappable_alignment'),
 ('same_window','same_window_not_independent'),
 ('end_disagrees','windows_disagree'),
 ('next_disagrees','windows_disagree'),
 ('before_last_word','outside_terminal_speech_region'),
 ('overlap','outside_terminal_speech_region'),
 ('next_outside','outside_terminal_speech_region'),
 ('already_quiet','original_endpoint_already_quiet'),
 ('no_audio','original_endpoint_not_measurable'),
 ('candidate_active','candidate_not_quiet_at_all_frozen_levels'),
 ('no_change','within_frame_tolerance'),
])
def test_evidence_gaps_and_clean_endpoints_do_not_change_time(mode,reason):
    c=case();rows=observations();quiet=lambda t:t!=10.
    if mode=='missing':rows[0]=None
    if mode=='same_window':c['windows'][1]=deepcopy(c['windows'][0])
    if mode=='end_disagrees':rows[1]['left_end']+=.1
    if mode=='next_disagrees':rows[1]['right_start']+=.1
    if mode=='before_last_word':c['final_word_start']=9.9
    if mode=='overlap':rows=[dict(left_end=10.5,right_start=10.4)]*2
    if mode=='next_outside':rows=[dict(left_end=9.7,right_start=14.)]*2
    if mode=='already_quiet':quiet=lambda t:True
    if mode=='no_audio':quiet=lambda t:None
    if mode=='candidate_active':quiet=lambda t:False
    if mode=='no_change':rows=observations(10.)
    result=assess(c,rows,quiet)
    assert result['reason']==reason
    assert result['candidate_end'] is None


def payload():
    return {'tiers':{'words':{'entries':[[0.,1.,'ending'],[1.2,2.,'next']]},
                     'phones':{'entries':[[0.,.5,'e'],[.5,.9,'s'],[1.2,1.6,'n'],[1.6,2.,'e']]}}}


def test_phonetic_edges_use_spoken_phone_not_word_interval_or_shared_boundary():
    assert aligned_edges(payload(),['ending'],['next'],10.)=={'left_end':10.9,'right_start':11.2}


@pytest.mark.parametrize('mode',['wrong_text','silence_edge','nan','reversed_phones','overlap_words','no_phones'])
def test_unreliable_phonetic_mapping_is_not_evidence(mode):
    p=payload()
    if mode=='wrong_text':p['tiers']['words']['entries'][0][2]='different'
    if mode=='silence_edge':p['tiers']['phones']['entries'][1][2]='sil'
    if mode=='nan':p['tiers']['words']['entries'][0][0]=float('nan')
    if mode=='reversed_phones':p['tiers']['phones']['entries'].reverse()
    if mode=='overlap_words':p['tiers']['words']['entries'][1][0]=.8
    if mode=='no_phones':p['tiers']['phones']['entries']=[]
    assert aligned_edges(p,['ending'],['next'],10.) is None
