"""Run a local, bounded speaker-diarization probe without changing subtitles.

Speaker IDs are only consistent within this one audio crop. This diagnostic
writes acoustic evidence, not verified people or automatic subtitle boundaries.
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


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def overlap_durations(start, end, turns):
    """Return per-speaker raw overlap; overlapped speech may count twice."""
    result = {}
    for turn in turns:
        overlap = max(0.0, min(end, turn['end_seconds']) - max(start, turn['start_seconds']))
        if overlap:
            label = turn['speaker']
            result[label] = result.get(label, 0.0) + overlap
    return {key: round(value, 6) for key, value in sorted(result.items())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audio', type=Path)
    parser.add_argument('--start', type=float, required=True)
    parser.add_argument('--duration', type=float, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--model-id', default='pyannote/speaker-diarization-3.1')
    parser.add_argument('--offline', action='store_true', help='Require models already cached locally')
    args = parser.parse_args()
    if args.start < 0 or args.duration <= 0 or args.duration > 300:
        parser.error('start must be non-negative; duration must be in (0, 300] seconds')
    if not args.audio.is_file():
        parser.error('audio does not exist')
    if args.output.exists():
        parser.error('output already exists')
    if args.offline:
        os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ.setdefault('MPLCONFIGDIR', str(Path(tempfile.gettempdir()) / 'speaker-probe-matplotlib'))
    import soundfile as sf
    import numpy as np
    import torch
    import pyannote.audio
    from pyannote.audio import Pipeline
    from pyannote.audio.core.task import Problem, Resolution, Specifications
    from torch.torch_version import TorchVersion
    from huggingface_hub import hf_hub_download

    started = time.monotonic()
    random.seed(0)
    np.random.seed(0)
    torch.manual_seed(0)
    # These are the concrete, installed PyTorch/pyannote metadata types needed
    # by the locally cached checkpoint; do not disable weights-only loading.
    with torch.serialization.safe_globals([TorchVersion, Specifications, Problem, Resolution]):
        pipeline = Pipeline.from_pretrained(args.model_id)
    if pipeline is None:
        raise RuntimeError('The speaker model could not be loaded')
    torch.set_num_threads(min(4, max(1, os.cpu_count() or 1)))
    with tempfile.TemporaryDirectory(prefix='speaker-probe-') as folder:
        wav = Path(folder) / 'excerpt.wav'
        subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(args.start), '-i', str(args.audio),
                        '-t', str(args.duration), '-vn', '-ac', '1', '-ar', '16000', str(wav)],
                       check=True, capture_output=True)
        audio, sample_rate = sf.read(wav, dtype='float32')
        if audio.ndim != 1 or not len(audio):
            raise ValueError('Expected non-empty mono audio')
        excerpt_sha = sha256_file(wav)
        annotation = pipeline({'waveform': torch.tensor(audio).unsqueeze(0), 'sample_rate': sample_rate})
    annotation = getattr(annotation, 'speaker_diarization', annotation)
    turns = [{'start_seconds': round(turn.start + args.start, 6),
              'end_seconds': round(turn.end + args.start, 6), 'speaker': str(label)}
             for turn, _, label in annotation.itertracks(yield_label=True)]
    model_files = {}
    model_artifacts = [(args.model_id, 'config.yaml')]
    if args.model_id == 'pyannote/speaker-diarization-3.1':
        model_artifacts.extend([('pyannote/segmentation-3.0', 'pytorch_model.bin'),
                                ('pyannote/wespeaker-voxceleb-resnet34-LM', 'pytorch_model.bin')])
    for repo, filename in model_artifacts:
        try:
            path = Path(hf_hub_download(repo, filename, local_files_only=True))
            model_files[f'{repo}/{filename}'] = {'sha256': sha256_file(path), 'resolved_path': str(path.resolve())}
        except Exception:
            model_files[f'{repo}/{filename}'] = None
    result = {'scope': 'Independent cropped-audio speaker diarization; no changes to formal output.',
              'audio': str(args.audio), 'audio_sha256': sha256_file(args.audio),
              'excerpt_sha256': excerpt_sha, 'start_seconds': args.start, 'duration_seconds': args.duration,
              'sample_rate': sample_rate, 'model_id': args.model_id,
              'random_seed': 0,
              'pyannote_version': pyannote.audio.__version__, 'torch_version': str(torch.__version__),
              'model_files': model_files, 'implementation_sha256': sha256_file(Path(__file__)),
              'turns': turns, 'elapsed_seconds': time.monotonic()-started,
              'limitations': ['Speaker labels are local to this crop and not person identities.',
                              'No alignment correction, audio listening, calibrated confidence, or automatic boundary decisions.',
                              'Model file provenance describes this run and is not proof of correctness.']}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write('\n')
    print(f"Wrote {args.output}; {len(turns)} speaker turns")


if __name__ == '__main__':
    main()
