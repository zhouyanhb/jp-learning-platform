"""Fix-3B: generate exploratory recovery candidates from reverified current PCM.

No reference spans, labels, scoring, or text changes enter generation. A successful
run does not certify pronunciation completeness or historical PCM byte identity.
"""
import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import asdict
from pathlib import Path

import numpy as np

from pcm_preflight import (MANIFEST, RATE, RECOVERY_SCOPE, PCMCache, PreflightError,
                           adapt_sample, check_sample, check_hashes, file_digest,
                           pcm_digest, require, slice_pcm, validate_pcm)

CORE_DIR = Path(__file__).resolve().parents[1] / 'round26-local-acoustic-realigner'
sys.path.insert(0, str(CORE_DIR))
from acoustic_core import AcousticRegionDetector, AcousticSpanCandidateGenerator

THRESHOLDS = (0.01, 0.03, 0.05)
PARAMETERS = dict(sample_rate=RATE, window_ms=20.0, step_ms=10.0,
                  thresholds=list(THRESHOLDS), max_extend_before=3,
                  max_extend_after=3, max_candidate_duration_samples=None)
# Compare actual immutable inputs, not temporary normalization filenames.
PCM_FIELDS = ('source_audio', 'source_sha256', 'full_pcm_sha256', 'window_pcm_sha256',
              'total_pcm_samples', 'window_start', 'window_end', 'window_start_sample',
              'window_end_sample', 'expected_window_samples', 'actual_window_samples',
              'expected_count_basis', 'sample_rate', 'channels', 'dtype', 'finite_pcm',
              'historical_evidence_sha256', 'seek_comparison', 'historical_pcm_identity')
ANCHOR_FIELDS = ('target_index', 'token', 'frame_index', 'probability', 'local_time_seconds',
                 'global_time_seconds', 'global_sample', 'local_sample', 'sample_rate', 'source_audio')


def _anchor_key(anchor):
    return tuple(anchor[k] for k in ANCHOR_FIELDS)


def compare_preflight(previous, current):
    """Reject changed inputs even if the new preflight would itself return OK."""
    require(current.get('status') == 'OK', current.get('reason') or 'Current preflight failed',
            current.get('status', 'BLOCKED'))
    for row in (previous, current):
        require(all(row.get(k) == 'OK' for k in ('status', 'adapter_status', 'loader_status')),
                'Preflight or Loader not OK', 'BLOCKED')
        require(row.get('historical_evidence_unchanged') is True and row.get('finite_pcm') is True,
                'Preflight integrity not established')
        require(bool(row.get('anchors')), 'Missing anchors', 'BLOCKED')
    for field in ('sample_id', 'target_text', *PCM_FIELDS):
        require(field in previous and field in current and previous[field] == current[field],
                f'Preflight mismatch: {field}')
    require([_anchor_key(a) for a in previous['anchors']] == [_anchor_key(a) for a in current['anchors']],
            'Preflight anchor sequence changed')


def export_wav(path, segment):
    """Deterministic mono PCM16, no gain normalization or sample stitching."""
    validate_pcm(segment)
    # Historical WAV writers truncate toward zero after multiplying by 32767.
    # Explicit clipping avoids int16 wraparound if the decoder overshoots.
    clipped = int(np.count_nonzero((segment < -1) | (segment > 1)))
    raw = (np.clip(segment, -1, 1) * 32767).astype('<i2').tobytes()
    with Path(path).open('xb') as file:
        with wave.open(file, 'wb') as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(RATE)
            out.writeframes(raw)
    with wave.open(str(path), 'rb') as reader:
        require((reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getnframes())
                == (1, 2, RATE, len(segment)), 'WAV metadata mismatch')
        require(reader.readframes(len(segment)+1) == raw, 'WAV PCM mismatch')
    return dict(wav_sha256=file_digest(path), float32_pcm_sha256=pcm_digest(segment),
                frames=len(segment), sample_rate=RATE, channels=1, sample_width=2,
                clipped_samples=clipped, quantization='clip[-1,1]*32767; truncate toward zero; little-endian PCM16')


def generate(local_pcm, offset, anchors, output_dir):
    """Pure generation inputs are only a validated window, offset and ALL anchors."""
    validate_pcm(local_pcm)
    require(type(offset) is int and offset >= 0, 'Invalid window offset')
    require(bool(anchors) and all(type(a) is int and offset <= a < offset+len(local_pcm) for a in anchors),
            'Invalid or missing global anchors')
    require(anchors == sorted(anchors), 'Unordered anchors')
    detector = AcousticRegionDetector(RATE, window_ms=20, step_ms=10, thresholds=list(THRESHOLDS))
    groups = detector.detect_all_regions(local_pcm)
    require(set(groups) == set(THRESHOLDS), 'Missing threshold groups')
    regions = [r for t in THRESHOLDS for r in groups[t]]
    generator = AcousticSpanCandidateGenerator(max_extend_before=3, max_extend_after=3)
    spans = generator.generate_candidates(local_pcm, offset, regions, anchors)
    result = dict(regions_by_threshold={str(t): [asdict(r) for r in groups[t]] for t in THRESHOLDS},
                  anchor_samples=anchors, candidates=[])
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    seen = set()
    for i, span in enumerate(sorted(spans, key=lambda s:(s.start_sample, s.end_sample_exclusive))):
        lo, hi = span.start_sample, span.end_sample_exclusive
        require(type(lo) is int and type(hi) is int and offset <= lo <= min(anchors) <= max(anchors) < hi <= offset+len(local_pcm),
                'Candidate violates global bounds or full anchor hull')
        require((lo, hi) not in seen, 'Duplicate candidate boundaries')
        seen.add((lo, hi))
        meta = asdict(span)
        thresholds = span.source_mapping.get('source_thresholds', [])
        require(bool(thresholds) and all(t in THRESHOLDS for t in thresholds), 'Missing candidate provenance')
        segment = slice_pcm(local_pcm, lo-offset, hi-offset)
        name = f'candidate_{i:03d}.wav'
        wav = export_wav(output_dir/name, segment)
        meta.update(candidate_id=f'candidate_{i:03d}', audio_path=name,
                    local_start_sample=lo-offset, local_end_sample_exclusive=hi-offset,
                    start_time=lo/RATE, end_time=hi/RATE, duration_samples=hi-lo,
                    duration_ms=(hi-lo)*1000/RATE, anchor_count=len(anchors),
                    covers_all_anchors=True, pronunciation_completeness='UNASSESSED', **wav)
        result['candidates'].append(meta)
    return result


def run(root, preflight_path, output_dir):
    root = Path(root).resolve(); preflight_path = Path(preflight_path).resolve()
    out = Path(output_dir).resolve()
    manifest = root/MANIFEST
    before = file_digest(manifest)
    preflight_sha = file_digest(preflight_path)
    previous = json.loads(preflight_path.read_text(encoding='utf-8'))
    require(previous.get('status') == 'OK' and previous.get('manifest_unchanged') is True,
            'Prior PCM preflight did not pass', 'BLOCKED')
    require(previous.get('scope') == 'current_pcm_preflight_not_historical_byte_identity', 'Unexpected preflight scope')
    require(previous.get('manifest_sha256') == before, 'Manifest differs from accepted preflight')
    version = subprocess.run(['ffmpeg','-version'], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    require(previous.get('ffmpeg_version') == version, 'FFmpeg version changed; rerun preflight')
    rows = previous['samples']
    require(len(rows) == len(RECOVERY_SCOPE) and {r['sample_id'] for r in rows} == set(RECOVERY_SCOPE),
            'Preflight recovery scope mismatch')
    samples = json.loads(manifest.read_text(encoding='utf-8'))['samples']
    out.mkdir(parents=True, exist_ok=False)
    cache = PCMCache(); results = []
    for old in rows:
        sid = old['sample_id']
        row = dict(sample_id=sid, status='BLOCKED', reason=None, candidates=[])
        staging = None
        try:
            matches = [s for s in samples if s['sample_id'] == sid]
            require(len(matches)==1, 'Missing or duplicate manifest sample')
            sample = {k:v for k,v in matches[0].items() if k in ('sample_id','target_text','source_audio','evidence_paths','ctc_target_text')}
            adapted = adapt_sample(root, sample, out/'normalized')
            fresh = check_sample(root, sample, adapted, cache)
            compare_preflight(old, fresh)
            pcm, source_sha, full_sha = cache.get(fresh['source_audio'])
            lo, hi = fresh['window_start_sample'], fresh['window_end_sample']
            local = slice_pcm(pcm, lo, hi)
            require(source_sha == fresh['source_sha256'] and full_sha == fresh['full_pcm_sha256'] and
                    pcm_digest(local) == fresh['window_pcm_sha256'], 'PCM changed after preflight')
            staging = Path(tempfile.mkdtemp(prefix='.staging_',dir=out))
            generated = generate(local, lo, [a['global_sample'] for a in fresh['anchors']], staging/'audio')
            check_hashes(fresh['historical_evidence_sha256'])
            require(file_digest(fresh['source_audio']) == source_sha and file_digest(manifest)==before and
                    file_digest(preflight_path)==preflight_sha, 'Input changed during generation')
            row.update(generated, pcm_preflight=fresh)
            if generated['candidates']:
                (staging/'audio').rename(out/sid)
                for c in row['candidates']:
                    c['audio_path'] = f'{sid}/{c["audio_path"]}'
                row.update(status='OK', reason='Exploratory candidates generated; completeness unassessed')
            else:
                row.update(status='BLOCKED', reason='No legal acoustic candidate')
        except PreflightError as exc:
            row.update(status=exc.status, reason=str(exc), candidates=[])
        except OSError as exc:
            row.update(status='BLOCKED', reason=str(exc), candidates=[])
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            row.update(status='INVALID', reason=str(exc), candidates=[])
        finally:
            if staging is not None:
                shutil.rmtree(staging)
        results.append(row)
        print(f'{sid}: {row["status"]} — {len(row["candidates"])} candidates — {row["reason"]}', flush=True)
    unchanged = file_digest(manifest)==before and file_digest(preflight_path)==preflight_sha
    status = ('INVALID' if not unchanged or any(r['status']=='INVALID' for r in results) else
              'OK' if all(r['status']=='OK' for r in results) else 'BLOCKED')
    result = dict(scope='exploratory_recovery_candidate_generation', status=status,
                  manifest_sha256=before, manifest_and_preflight_unchanged=unchanged,
                  preflight_path=str(preflight_path), preflight_sha256=preflight_sha, ffmpeg_version=version,
                  parameters=PARAMETERS, unique_full_decodes=len(cache.items), samples=results,
                  candidate_count=sum(len(r['candidates']) for r in results),
                  safety_controls='not executed; separate future text safety evaluation')
    (out/'candidate_details.json').write_text(json.dumps(result, ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(f'Report: {out / "candidate_details.json"}',flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path.cwd())
    parser.add_argument('--preflight',type=Path,required=True)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args()
    try:
        return 0 if run(args.root,args.preflight,args.output_dir)['status']=='OK' else 1
    except (PreflightError, OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f'Candidate generation refused: {exc}', file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
