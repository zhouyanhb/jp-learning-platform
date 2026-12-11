"""Audio-only local speaker-anchor diagnostic; never edits subtitle output.

Group nearby speech with offline pyannote, exclude all target windows from
anchors, then rank ECAPA context centroids for each target. Compare relations
across two context sizes, never cluster IDs across separate model runs.
No transcript, speaker count, reference label or evaluation answer is read.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import time

CONTEXT_MARGINS = (8., 16.)
MIN_ANCHOR_SECONDS = 1.0
MAX_ANCHOR_SECONDS = 3.0
MIN_ANCHORS_PER_GROUP = 2


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate_cases(payload):
    allowed = {'id', 'audio', 'audio_sha256', 'left_range', 'right_range'}
    ids = set()
    for case in payload['cases']:
        if set(case) != allowed or case['id'] in ids:
            raise ValueError('Only audio identification and target windows are accepted')
        ids.add(case['id'])
        for key in ('left_range', 'right_range'):
            a, b = case[key]
            if not 0 <= a < b or b - a > 20:
                raise ValueError('Invalid target range')


def subtract_windows(start, end, targets, guard=.15):
    parts = [(start, end)]
    for lo, hi in sorted(targets):
        lo, hi = lo - guard, hi + guard
        updated = []
        for a, b in parts:
            if b <= lo or hi <= a:
                updated.append((a, b))
            else:
                if a < lo:
                    updated.append((a, lo))
                if hi < b:
                    updated.append((hi, b))
        parts = updated
    return parts


def context_regions(cases, margin):
    regions = []
    for case in sorted(cases, key=lambda c: (c['audio'], c['left_range'][0])):
        start = max(0., min(case['left_range'][0], case['right_range'][0]) - margin)
        end = max(case['left_range'][1], case['right_range'][1]) + margin
        if (regions and regions[-1]['audio'] == case['audio']
                and start <= regions[-1]['end'] and end - regions[-1]['start'] <= 90):
            regions[-1]['end'] = max(end, regions[-1]['end'])
            regions[-1]['cases'].append(case)
        else:
            regions.append(dict(audio=case['audio'], start=start, end=end, cases=[case]))
    return regions


def anchor_windows(turns, targets):
    anchors = []
    for turn in turns:
        # Avoid inferred speaker-edge transitions, independently of targets.
        for a, b in subtract_windows(turn['start_seconds'] + .10,
                                     turn['end_seconds'] - .10, targets):
            cursor = a
            while b - cursor >= MIN_ANCHOR_SECONDS:
                end = min(cursor + MAX_ANCHOR_SECONDS, b)
                anchors.append(dict(start=cursor, end=end, speaker=turn['speaker']))
                cursor = end
    return anchors


def decode(audio, start, end):
    import numpy as np
    result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', str(start),
                             '-i', str(audio), '-t', str(end - start), '-vn',
                             '-ac', '1', '-ar', '16000', '-f', 'f32le', '-'],
                            capture_output=True, check=True, timeout=30)
    return np.frombuffer(result.stdout, dtype='<f4').copy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audio_input', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('output already exists')
    payload = json.loads(args.audio_input.read_text())
    validate_cases(payload)
    args.output.mkdir(parents=True)
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ.setdefault('MPLCONFIGDIR', str(Path(tempfile.gettempdir()) / 'context-speaker-mpl'))
    import numpy as np
    import torch
    import pyannote.audio
    from pyannote.audio import Pipeline
    from pyannote.audio.core.task import Problem, Resolution, Specifications
    from speechbrain.inference.speaker import EncoderClassifier
    from torch.torch_version import TorchVersion
    from huggingface_hub import hf_hub_download

    random.seed(0)
    np.random.seed(0)
    torch.manual_seed(0)
    torch.set_num_threads(min(4, max(1, os.cpu_count() or 1)))
    model_files = {}
    for repo, filename in [('pyannote/speaker-diarization-3.1', 'config.yaml'),
                           ('pyannote/segmentation-3.0', 'pytorch_model.bin'),
                           ('pyannote/wespeaker-voxceleb-resnet34-LM', 'pytorch_model.bin')]:
        model_files[repo + '/' + filename] = digest(hf_hub_download(repo, filename, local_files_only=True))
    with torch.serialization.safe_globals([TorchVersion, Specifications, Problem, Resolution]):
        diarizer = Pipeline.from_pretrained('pyannote/speaker-diarization-3.1')
    model_path = Path.home() / '.cache/huggingface/hub/models--speechbrain--spkrec-ecapa-voxceleb/snapshots/0f99f2d0ebe89ac095bcc5903c4dd8f72b367286'
    model_files.update({'ecapa/' + name: digest(model_path / name) for name in (
        'hyperparams.yaml', 'embedding_model.ckpt', 'mean_var_norm_emb.ckpt',
        'classifier.ckpt', 'label_encoder.txt')})
    embedder = EncoderClassifier.from_hparams(source=str(model_path),
        savedir=str(args.output / 'model-links'), overrides={'pretrained_path': str(model_path)},
        run_opts={'device': 'cpu'})
    for case in payload['cases']:
        if digest(case['audio']) != case['audio_sha256']:
            raise ValueError('Audio digest mismatch')
    rows, region_logs, target_cache = [], [], {}
    started = time.monotonic()
    def embedding(signal):
        if len(signal) < 1600:
            raise ValueError('Too little audio')
        with torch.no_grad():
            vector = embedder.encode_batch(torch.from_numpy(signal).unsqueeze(0)).reshape(-1)
        if not torch.isfinite(vector).all():
            raise ValueError('Non-finite embedding')
        return torch.nn.functional.normalize(vector, dim=0)

    for margin in CONTEXT_MARGINS:
        for region_index, region in enumerate(context_regions(payload['cases'], margin)):
            print('context', margin, region_index, region['start'], region['end'], flush=True)
            signal = decode(region['audio'], region['start'], region['end'])
            annotation = diarizer({'waveform': torch.from_numpy(signal).unsqueeze(0), 'sample_rate': 16000})
            annotation = getattr(annotation, 'speaker_diarization', annotation)
            turns = [dict(start_seconds=turn.start + region['start'],
                          end_seconds=turn.end + region['start'], speaker=str(label))
                     for turn, _, label in annotation.itertracks(yield_label=True)]
            # All targets in the recording are excluded, not merely this case.
            targets = [c[key] for c in payload['cases'] if c['audio'] == region['audio']
                       for key in ('left_range', 'right_range')]
            anchors = anchor_windows(turns, targets)
            grouped = {}
            for anchor in anchors:
                a = round((anchor['start'] - region['start']) * 16000)
                b = round((anchor['end'] - region['start']) * 16000)
                grouped.setdefault(anchor['speaker'], []).append(embedding(signal[max(0, a):b]))
            prototypes = {name: torch.nn.functional.normalize(torch.stack(values).mean(dim=0), dim=0)
                          for name, values in grouped.items() if len(values) >= MIN_ANCHORS_PER_GROUP}
            log = dict(margin=margin, audio=region['audio'], start=region['start'], end=region['end'],
                       turns=turns, anchors=anchors, eligible_group_counts={k: len(v) for k, v in grouped.items()})
            region_logs.append(log)
            for case in region['cases']:
                sides = {}
                for side in ('left', 'right'):
                    a, b = case[side + '_range']
                    key = (case['audio'], a, b)
                    if key not in target_cache:
                        target_cache[key] = embedding(decode(case['audio'], a, b))
                    ranked = sorted(((name, float(torch.dot(target_cache[key], proto)))
                                     for name, proto in prototypes.items()), key=lambda pair: pair[1], reverse=True)
                    sides[side] = dict(ranking=ranked, best=ranked[0][0] if len(ranked) >= 2 else None,
                                       margin=ranked[0][1] - ranked[1][1] if len(ranked) >= 2 else None)
                left, right = sides['left']['best'], sides['right']['best']
                relation = ('same' if left == right else 'different') if left and right else 'uncertain'
                rows.append(dict(id=case['id'], context_margin=margin, relation=relation,
                                 sides=sides, eligible_context_groups=len(prototypes),
                                 reason='uncalibrated_context_ranking' if left and right else 'insufficient_context_anchors'))
            (args.output / 'partial.json').write_text(json.dumps({'regions': region_logs, 'observations': rows}, indent=2) + '\n')
    results = []
    for case in payload['cases']:
        observations = [row for row in rows if row['id'] == case['id']]
        relations = {row['relation'] for row in observations}
        stable = len(observations) == len(CONTEXT_MARGINS) and len(relations) == 1 and 'uncertain' not in relations
        results.append(dict(id=case['id'], relation=next(iter(relations)) if stable else 'uncertain',
                            status='stable_diagnostic_candidate' if stable else 'abstained', observations=observations))
    result = dict(scope='Uncalibrated development diagnostic only. No production decision or subtitle edits.',
                  input_sha256=digest(args.audio_input), implementation_sha256=digest(__file__),
                  model_files_sha256=model_files, elapsed_seconds=round(time.monotonic() - started, 3),
                  parameters=dict(context_margins=CONTEXT_MARGINS, min_anchor_seconds=MIN_ANCHOR_SECONDS,
                                  min_anchors_per_group=MIN_ANCHORS_PER_GROUP, max_anchor_seconds=MAX_ANCHOR_SECONDS),
                  regions=region_logs, cases=results)
    (args.output / 'predictions.json').write_text(json.dumps(result, indent=2) + '\n')
    print('finished', len(results), 'cases', result['elapsed_seconds'], 'seconds', flush=True)


if __name__ == '__main__':
    main()
