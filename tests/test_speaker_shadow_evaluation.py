"""Focused, dependency-free checks for speaker evidence evaluation."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

def load(name):
    spec = spec_from_file_location(name, ROOT / 'experiments' / f'{name}.py')
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_reference_speaker_handles_fullwidth_digits_without_guessing_missing_labels():
    module = load('evaluate_speaker_shadow')
    assert module.reference_speaker('男１：そうですね。') == '男1'
    assert module.reference_speaker('男1:そうですね。') == '男1'
    assert module.reference_speaker('女２：はい。') == '女2'
    assert module.reference_speaker('話者不明です。') is None


def test_overlap_comparison_exposes_mixed_cue_and_does_not_guess_missing_voice():
    module = load('evaluate_speaker_shadow')
    manifest = {'annotations': [{'subtitle_index': 0, 'reference_line': 1, 'anchor': 'はい'},
                                {'subtitle_index': 1, 'reference_line': 2, 'anchor': 'そう'},
                                {'subtitle_index': 2, 'reference_line': 2, 'anchor': '続く'}]}
    final = {'subtitles': [{'index': 0, 'text': 'はい', 'start_seconds': 0.0, 'end_seconds': 2.0},
                           {'index': 1, 'text': 'そう', 'start_seconds': 2.0, 'end_seconds': 3.0},
                           {'index': 2, 'text': '続く', 'start_seconds': 3.0, 'end_seconds': 4.0}]}
    probe = {'start_seconds': 0.0, 'duration_seconds': 4.0, 'turns': [
        {'start_seconds': 0.0, 'end_seconds': 1.2, 'speaker': 'S0'},
        {'start_seconds': 1.2, 'end_seconds': 2.0, 'speaker': 'S1'},
        {'start_seconds': 2.0, 'end_seconds': 3.0, 'speaker': 'S1'}]}
    result = module.evaluate(manifest, final, ['男１：はい', '女：そう続く'], probe)
    assert result['subtitle_labels'][0]['multiple_speakers_in_interval'] is True
    assert result['subtitle_labels'][0]['speaker_overlap_seconds'] == {'S0': 1.2, 'S1': 0.8}
    assert result['boundaries'][0]['reference'] == 'different'
    assert result['boundaries'][0]['agrees_with_reference'] is True
    assert result['boundaries'][1]['dominant_overlap_observation'] == 'unknown'
    assert result['boundaries'][1]['agrees_with_reference'] is None
    assert result['counts'] == {'boundaries': 2, 'agree': 1, 'disagree': 0, 'unknown': 1}


def test_invalid_reference_or_crop_is_rejected():
    module = load('evaluate_speaker_shadow')
    final = {'subtitles': [{'index': 3, 'text': 'はい', 'start_seconds': 2.0, 'end_seconds': 3.0}]}
    manifest = {'annotations': [{'subtitle_index': 3, 'reference_line': 1, 'anchor': 'はい'}]}
    with pytest.raises(ValueError, match='anchor or speaker'):
        module.evaluate(manifest, final, ['話者不明：はい'], {'start_seconds': 0, 'duration_seconds': 4, 'turns': []})
    with pytest.raises(ValueError, match='not wholly inside'):
        module.evaluate(manifest, final, ['男１：はい'], {'start_seconds': 0, 'duration_seconds': 2.5, 'turns': []})
