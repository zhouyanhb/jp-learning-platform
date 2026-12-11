"""Propose diagnostic recuts from user tail review and two VAD configurations.

This never changes production transcripts or declares a recut clean. VAD
locates speech activity, not speaker identity or phonetic completeness.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def propose_tail(start, end, status, profiles, *, agreement=.064, padding=.06):
    if status == 'complete_clean':
        return {'status': 'retained_user_confirmed', 'proposed_end': end}
    if status not in {'clipped_tail', 'mixed_tail', 'abrupt_tail_unverified'}:
        return {'status': 'unresolved', 'reason': 'unsupported_review'}
    if len(profiles) != 2:
        return {'status': 'unresolved', 'reason': 'two_profiles_required'}
    observations = []
    for speech in profiles:
        if any(a >= b for a, b in speech) or any(a[1] > b[0] for a, b in zip(speech, speech[1:])):
            return {'status': 'unresolved', 'reason': 'invalid_speech_intervals'}
        candidates = [(i, a, b) for i, (a, b) in enumerate(speech)
                      if b > start and a < end and
                      (b < end if status == 'mixed_tail' else a <= end <= b)]
        if not candidates:
            return {'status': 'unresolved', 'reason': 'no_supported_target_speech'}
        i, a, b = candidates[-1]
        if i + 1 == len(speech):
            return {'status': 'unresolved', 'reason': 'following_speech_not_observed'}
        following = speech[i + 1][0]
        if following - b < .10:
            return {'status': 'unresolved', 'reason': 'no_stable_quiet_gap'}
        observations.append({'speech_end': b, 'following_onset': following})
    if abs(observations[0]['speech_end'] - observations[1]['speech_end']) > agreement:
        return {'status': 'unresolved', 'reason': 'vad_profiles_disagree', 'observations': observations}
    speech_end = max(o['speech_end'] for o in observations)
    following = min(o['following_onset'] for o in observations)
    proposed = round(min(speech_end + padding, (speech_end + following) / 2), 6)
    if not start < proposed < following or abs(proposed - end) > 1.2:
        return {'status': 'unresolved', 'reason': 'out_of_bounds', 'observations': observations}
    if (status == 'mixed_tail' and proposed >= end
            or status != 'mixed_tail' and proposed <= end):
        return {'status': 'unresolved', 'reason': 'direction_conflicts_with_review', 'observations': observations}
    return {'status': 'candidate_needs_listening', 'proposed_end': proposed,
            'observations': observations, 'padding_after_detected_speech': padding}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('review', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists')
    args.output.mkdir(parents=True)
    import numpy as np
    from faster_whisper.vad import get_speech_timestamps, VadOptions
    from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window
    cases = json.loads(args.review.read_text())['cases']
    rows, hashes = [], {}
    for case in cases:
        audio = Path(case['audio'])
        if audio not in hashes:
            hashes[audio] = hashlib.sha256(audio.read_bytes()).hexdigest()
        if hashes[audio] != case['audio_sha256']:
            raise ValueError('source audio identity mismatch')
        row = dict(case)
        row['proposals'] = {}
        for side in ('left', 'right'):
            start, end = case[side + '_range']
            status = case[side + '_status']
            observations = []
            for margin, threshold, negative in ((1., .35, .15), (1.15, .5, .25)):
                origin = max(0., start - margin)
                samples = decode_audio_window(audio, origin, end + 1.5)
                if samples is None:
                    raise RuntimeError('could not decode context')
                speech = get_speech_timestamps(samples, VadOptions(
                    threshold=threshold, neg_threshold=negative,
                    min_silence_duration_ms=100, speech_pad_ms=0))
                observations.append([(round(origin + s['start'] / 16000, 6),
                                      round(origin + s['end'] / 16000, 6)) for s in speech])
            proposal = propose_tail(start, end, status, observations)
            proposal['vad_intervals'] = observations
            if proposal['status'] == 'candidate_needs_listening':
                proposed = proposal['proposed_end']
                samples = decode_audio_window(audio, proposed - .005, proposed + .005)
                rms = float(np.sqrt(np.mean(samples.astype('float64') ** 2)))
                proposal['cut_rms_dbfs'] = round(20 * np.log10(max(rms, 1e-10)), 2)
                if rms > 10 ** (-45 / 20):
                    proposal.update(status='unresolved', reason='proposed_cut_not_quiet')
            if proposal['status'] in {'candidate_needs_listening', 'retained_user_confirmed'}:
                filename = f"{case['review_id']}-{'A' if side == 'left' else 'B'}.wav"
                target = args.output / filename
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-ss', str(start),
                                '-i', str(audio), '-t', str(proposal['proposed_end'] - start),
                                '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(target)],
                               check=True, capture_output=True)
                proposal['file'] = str(target)
                proposal['file_sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
            row['proposals'][side] = proposal
        rows.append(row)
    result = {'scope': 'Diagnostic proposals only. New tails need user listening. '
                       'Original relationship labels are not automatically revalidated for expanded clips.',
              'review_sha256': hashlib.sha256(args.review.read_bytes()).hexdigest(),
              'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'production_modified': False, 'cases': rows}
    (args.output / 'proposals.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    for row in rows:
        print(row['review_id'], [(side, p['status'], p.get('proposed_end'), p.get('reason'))
                                 for side, p in row['proposals'].items()])


if __name__ == '__main__':
    main()
