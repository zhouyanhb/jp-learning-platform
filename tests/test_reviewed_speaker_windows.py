import hashlib
import pytest
from experiments.evaluate_reviewed_speaker_windows import evaluate


def inputs(tmp_path):
    audio=tmp_path/'audio.wav';audio.write_bytes(b'audio')
    case={'id':'one','audio':str(audio),'audio_sha256':hashlib.sha256(b'audio').hexdigest(),
          'context_start':0.,'context_end':10.,'relation':'different_speakers','relation_evidence':'reference',
          'turns':[{'speaker':'a','start_seconds':1.,'end_seconds':2.},
                   {'speaker':'b','start_seconds':3.,'end_seconds':4.}]}
    result={'id':'one','left-proposal':'complete_clean','right-proposal':'complete_clean','relation':'different',
            'left-proposal-range':[1.,2.],'right-proposal-range':[3.,4.]}
    return {'source':'utterance-window-review-v1','results':[result]}, {'cases':[case]}


def test_only_clean_confirmed_windows_are_compared(tmp_path):
    review, model=inputs(tmp_path);item=evaluate(review,model)[0]
    assert item['comparison_status']=='compared' and item['agrees_with_user'] is True
    review['results'][0]['left-proposal']='clipped'
    item=evaluate(review,model)[0]
    assert item['comparison_status']=='not_comparable' and 'model_observation' not in item


def test_short_model_voice_is_unknown_and_relation_conflicts_are_visible(tmp_path):
    review,model=inputs(tmp_path);review['results'][0]['relation']='same'
    model['cases'][0]['turns'][0]['end_seconds']=1.2
    item=evaluate(review,model)[0]
    assert item['comparison_status']=='model_insufficient_speech' and item['agrees_with_user'] is None
    assert item['reference_conflict'] is True


def test_incorrect_audio_or_invalid_ranges_never_match(tmp_path):
    review,model=inputs(tmp_path);review['results'][0]['left-proposal-range']=[-1,2]
    with pytest.raises(ValueError,match='outside model context'):evaluate(review,model)
    review['results'][0]['left-proposal-range']=[1,2]
    model['cases'][0]['audio_sha256']='0'*64
    with pytest.raises(ValueError,match='hash mismatch'):evaluate(review,model)
