"""Read-only PCM preflight for the recovery benchmark (no inference/candidates).

OK is current recording/coordinate compatibility, NOT historical byte identity.
A reproduced historical seek mismatch is INVALID for reuse on the full timeline.
"""
import argparse
import hashlib
import json
import math
import subprocess
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

import numpy as np

from historical_evidence_adapter import HistoricalEvidenceAdapter
from single_char_evidence_adapter import SingleCharEvidenceAdapter

RATE = 16000
MANIFEST = Path('experiments/round25-local-realignment-benchmark/benchmark_manifest_v2.json')
RECOVERY_SCOPE = ('028', '026', '030', '103')  # scope only; never coordinate data


class PreflightError(ValueError):
    def __init__(self, status, reason):
        super().__init__(reason)
        self.status = status


def require(condition, reason, status='INVALID'):
    if not condition:
        raise PreflightError(status, reason)


def file_digest(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def pcm_digest(pcm):
    return hashlib.sha256(pcm.tobytes(order='C')).hexdigest()


def validate_pcm(pcm, sample_rate=RATE):
    require(type(sample_rate) is int and sample_rate == RATE, 'Expected integer 16000 Hz')
    require(isinstance(pcm, np.ndarray) and pcm.ndim == 1 and pcm.dtype == np.dtype('<f4'),
            'Expected mono float32 PCM')
    require(pcm.size > 0, 'Empty PCM')
    require(bool(np.isfinite(pcm).all()), 'Non-finite PCM')
    return pcm


def decode(path, *, seek=None):
    # Exact historical argument order for Round 19 when seek is supplied;
    # otherwise the full decode used by Rounds 19B/20/21/24.
    cmd = ['ffmpeg', '-v', 'error']
    if seek is not None:
        start, end = seek
        cmd += ['-ss', str(start), '-t', str(end-start)]
    cmd += ['-i', str(path), '-ac', '1', '-ar', str(RATE), '-f', 'f32le', 'pipe:1']
    try:
        result = subprocess.run(cmd, check=True, capture_output=True)
    except FileNotFoundError as e:
        raise PreflightError('BLOCKED', 'ffmpeg not available') from e
    except subprocess.CalledProcessError as e:
        raise PreflightError('INVALID', f'ffmpeg decode failed: {e.stderr.decode(errors="replace")[:500]}') from e
    require(len(result.stdout) % 4 == 0, 'Truncated float32 stream')
    return validate_pcm(np.frombuffer(result.stdout, dtype='<f4'))


def window_indices(context):
    require(context is not None, 'Missing diagnostic context', 'BLOCKED')
    require(type(context.sample_rate) is int and context.sample_rate == RATE, 'Invalid coordinate rate')
    a, b = context.window_start, context.window_end
    require(a is not None and b is not None, 'Missing window bounds', 'BLOCKED')
    require(all(type(x) in (int, float) and math.isfinite(x) for x in (a,b)) and 0 <= a < b,
            'Invalid diagnostic window')
    # Match the historical generators, not candidate hull floor/ceil policy.
    lo, hi = round(a*RATE), round(b*RATE)
    require(0 <= lo < hi, 'Empty integer window')
    return lo, hi


def slice_pcm(pcm, lo, hi):
    require(type(lo) is int and type(hi) is int and 0 <= lo < hi <= len(pcm), 'PCM window out of bounds')
    return validate_pcm(pcm[lo:hi])


def compare_pcm(reference, local):
    validate_pcm(reference); validate_pcm(local)
    result = dict(reference_samples=len(reference), local_samples=len(local),
                  reference_sha256=pcm_digest(reference), local_sha256=pcm_digest(local),
                  exact=False, different_samples=None, max_abs_difference=None, rms_difference=None)
    if len(reference) == len(local):
        # Byte equality also distinguishes signed zero; differences are diagnostic only.
        result['exact'] = result['reference_sha256'] == result['local_sha256']
        result['different_samples'] = int(np.count_nonzero(reference.view('<u4') != local.view('<u4')))
        delta = reference.astype(np.float64) - local.astype(np.float64)
        result['max_abs_difference'] = float(np.max(np.abs(delta)))
        result['rms_difference'] = float(np.sqrt(np.mean(delta*delta)))
    return result


def check_hashes(expected):
    require(isinstance(expected, dict) and bool(expected), 'Missing historical evidence hashes', 'BLOCKED')
    for name, digest in expected.items():
        require(file_digest(name) == digest, f'Evidence changed: {name}')


class PCMCache:
    def __init__(self, decoder=decode):
        self.decoder = decoder
        self.items = {}

    def get(self, path):
        path = Path(path).resolve()
        require(path.is_file(), f'Missing recording: {path}', 'BLOCKED')
        if path not in self.items:
            digest = file_digest(path)
            pcm = validate_pcm(self.decoder(path))
            require(file_digest(path) == digest, 'Recording changed during decode')
            pcm.flags.writeable = False
            self.items[path] = (pcm, digest, pcm_digest(pcm))
        pcm, digest, decoded_digest = self.items[path]
        require(file_digest(path) == digest, 'Recording changed after decode')
        return pcm, digest, decoded_digest


def _one(paths, label):
    require(len(paths) == 1, f'Missing or ambiguous {label}', 'BLOCKED')
    return paths[0]


def adapt_sample(root, sample, normalized_dir):
    """Discover format from manifest paths, never from sample identifier."""
    common = {k: sample[k] for k in ('sample_id', 'target_text', 'source_audio')}
    paths = [root / p for p in sample['evidence_paths']]
    txt = [p for p in paths if p.name == 'results.txt']
    if txt:
        primary = _one(txt, 'primary TXT')
        gen = _one(sorted(p for p in primary.parent.glob('*.py') if not p.name.startswith('._')), 'primary generator')
        kwargs = dict(txt_path=primary, generator_path=gen, ctc_target_text=sample.get('ctc_target_text'))
        secondary = [p for p in paths if p.name == 'results.json' and 'round22-multi-region-diagnosis' in p.parts]
        if secondary:
            p = _one(secondary, 'Round 22 JSON')
            kwargs.update(secondary_json_path=p, secondary_generator_path=p.parent/'run_round22.py')
        return SingleCharEvidenceAdapter(root, normalized_dir).adapt_evidence(**common, **kwargs)
    primary = _one([p for p in paths if p.name == 'results.json' and 'round24-multichar-span-recovery' in p.parts], 'Round 24 JSON')
    return HistoricalEvidenceAdapter(root, normalized_dir).adapt_evidence(**common,
        json_path=primary, csv_path=primary.parent/'ctc_alignment.csv')


def check_sample(root, sample, adapted, cache):
    report = dict(sample_id=sample['sample_id'], target_text=sample.get('target_text'),
                  status='BLOCKED', reason=None, adapter_status=adapted.status.status,
                  loader_status=adapted.loader_result.status.status if adapted.loader_result else None,
                  historical_pcm_identity='BLOCKED',
                  historical_pcm_identity_reason='No historical source MP3 or float32 PCM digest established',
                  anchors=[], seek_comparison=None)
    try:
        if adapted.status.status != 'OK':
            raise PreflightError(adapted.status.status, adapted.status.reason)
        require(adapted.loader_result is not None and adapted.loader_result.status.status == 'OK',
                'Missing successful frozen Loader result', 'BLOCKED')
        anchors = adapted.loader_result.anchors
        require(bool(anchors) and adapted.anchors == anchors, 'Anchor sequence differs from Loader')
        target = adapted.loader_result.ctc_target or sample.get('target_text')
        require(isinstance(target, str) and len(anchors) == len(target), 'Incomplete anchor sequence')
        ctx = adapted.coordinate_context
        lo, hi = window_indices(ctx)
        provenance = adapted.provenance
        expected = provenance.get('diagnostic_samples')
        require(expected is not None, 'Missing historical diagnostic sample count', 'BLOCKED')
        require(type(expected) is int and expected == hi-lo, 'Historical count conflicts with integer window')
        source = (root / sample['source_audio']).resolve()
        hashes = provenance.get('evidence_sha256')
        check_hashes(hashes)
        report.update(source_audio=str(source), window_start=ctx.window_start, window_end=ctx.window_end,
                      window_start_sample=lo, window_end_sample=hi, expected_window_samples=expected,
                      expected_count_basis=provenance.get('diagnostic_samples_basis'),
                      sample_rate=RATE, channels=1, dtype='float32 little-endian',
                      historical_evidence_sha256=hashes,
                      standardized_evidence_path=str(adapted.standardized_evidence_path))
        for i, a in enumerate(anchors):
            require(a.target_index == i and a.token == target[i], 'Invalid anchor order/token')
            require(type(a.sample_rate) is int and a.sample_rate == RATE, 'Anchor sample rate mismatch')
            require(a.source_audio is not None and (root/Path(a.source_audio)).resolve() == source, 'Anchor source mismatch')
            require(type(a.global_sample) is int and lo <= a.global_sample < hi, 'Anchor outside integer PCM window')
            report['anchors'].append(dict(**asdict(a), local_sample=a.global_sample-lo))
        pcm, source_sha, full_sha = cache.get(source)
        report.update(source_sha256=source_sha, full_pcm_sha256=full_sha, total_pcm_samples=len(pcm))
        recorded_total = provenance.get('total_pcm_samples')
        if recorded_total is not None:
            require(type(recorded_total) is int and recorded_total == len(pcm), 'Decoded total differs from historical log')
        local = slice_pcm(pcm, lo, hi)
        report.update(actual_window_samples=len(local), window_pcm_sha256=pcm_digest(local), finite_pcm=True)
        # Only use seek for a historical seek producer, not as an optimization.
        basis = provenance.get('decode_basis')
        if basis == 'seek-window decode; full-PCM equivalence not yet verified':
            seek = cache.decoder(source, seek=(ctx.window_start, ctx.window_end))
            comparison = compare_pcm(local, seek)
            report['seek_comparison'] = comparison
            require(comparison['exact'], 'Historical seek decode differs from current full decode slice')
        else:
            require(basis == 'full decode then sample slice; actual PCM not available' or
                    (basis is None and provenance.get('total_pcm_samples') is not None),
                    'Unknown historical decode basis', 'BLOCKED')
        require(file_digest(source) == source_sha, 'Recording changed during preflight')
        report['status'] = 'OK'
        report['reason'] = 'Current PCM and coordinates compatible; historical byte identity unproven'
    except PreflightError as exc:
        report.update(status=exc.status, reason=str(exc))
    except OSError as exc:
        report.update(status='BLOCKED', reason=str(exc))
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        report.update(status='INVALID', reason=str(exc))
    finally:
        # Even a failed comparison must not conceal evidence changes.
        if report.get('historical_evidence_sha256'):
            try:
                check_hashes(report['historical_evidence_sha256'])
                report['historical_evidence_unchanged'] = True
            except (PreflightError, OSError) as exc:
                report.update(status='INVALID', reason=str(exc), historical_evidence_unchanged=False)
    return report


def run(root, output_dir, sample_ids=RECOVERY_SCOPE):
    root = Path(root).resolve()
    out = Path(output_dir).resolve()
    # Fresh directory only: no overwrite of frozen artifacts or earlier reports.
    out.mkdir(parents=True, exist_ok=False)
    manifest = root/MANIFEST
    original_hash = file_digest(manifest)
    samples = json.loads(manifest.read_text(encoding='utf-8'))['samples']
    cache = PCMCache()
    reports = []
    for sid in sample_ids:
        matches = [s for s in samples if s['sample_id'] == sid]
        try:
            sample = _one(matches, 'manifest sample')
            adapted = adapt_sample(root, sample, out/'normalized')
            row = check_sample(root, sample, adapted, cache)
        except PreflightError as exc:
            row = dict(sample_id=sid, status=exc.status, reason=str(exc))
        except OSError as exc:
            row = dict(sample_id=sid, status='BLOCKED', reason=str(exc))
        except (ValueError, TypeError, KeyError) as exc:
            row = dict(sample_id=sid, status='INVALID', reason=str(exc))
        reports.append(row)
        print(f'{sid}: {row["status"]} — {row["reason"]}', flush=True)
    version = subprocess.run(['ffmpeg','-version'], capture_output=True, text=True).stdout.splitlines()[0] if shutil.which('ffmpeg') else None
    unchanged = file_digest(manifest) == original_hash
    result = dict(scope='current_pcm_preflight_not_historical_byte_identity',
                  ffmpeg_version=version, manifest_sha256=original_hash, manifest_unchanged=unchanged,
                  unique_full_decodes=len(cache.items), samples=reports,
                  status='OK' if unchanged and all(r['status']=='OK' for r in reports) else
                         ('INVALID' if not unchanged or any(r['status']=='INVALID' for r in reports) else 'BLOCKED'))
    (out/'pcm_preflight_results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(f'Report: {out/"pcm_preflight_results.json"}', flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--output-dir', type=Path, help='New directory; must not exist')
    args = parser.parse_args()
    out = args.output_dir or Path(tempfile.mkdtemp(prefix='round27a_pcm_'))/'results'
    return 0 if run(args.root, out)['status']=='OK' else 1


if __name__ == '__main__':
    raise SystemExit(main())
