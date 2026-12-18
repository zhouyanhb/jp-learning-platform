"""Round 28A: read-only acoustic feature diagnostics; no score or selection.

Extract features from verified float32 windows, then join manual labels separately.
All fixed probe widths are exploratory measurement scales, not decision thresholds.
"""
import argparse
import json
import math
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

from pcm_preflight import (MANIFEST, RATE, PCMCache, PreflightError, require,
                           file_digest, pcm_digest, validate_pcm, slice_pcm, check_hashes)
from candidate_generation import compare_preflight

PROBE_MS = (10, 20, 40, 80)


def stats(segment, reference_rms):
    """Descriptive features only. High-band energy is not a speech classifier."""
    if not len(segment):
        return None
    x = np.asarray(segment, dtype=np.float64)
    rms = float(np.sqrt(np.mean(x*x)))
    peak = float(np.max(np.abs(x)))
    zcr = float(np.count_nonzero(np.signbit(x[1:]) != np.signbit(x[:-1]))/(len(x)-1)) if len(x)>1 else None
    power = abs(np.fft.rfft((x-x.mean())*np.hanning(len(x))))**2
    total = float(power.sum())
    high = float(power[np.fft.rfftfreq(len(x), 1/RATE)>=3000].sum()/total) if total>0 else None
    return dict(samples=len(x), rms=rms, rms_over_window_peak_rms=rms/reference_rms if reference_rms>0 else None,
                peak=peak, zero_crossing_rate=zcr, high_band_energy_fraction=high)


def peak_rms(pcm):
    # Same measurement scale as the detector; no thresholding.
    n, hop = 320, 160
    starts = range(0, max(1, len(pcm)-n+1), hop)
    return max(float(np.sqrt(np.mean(pcm[i:i+n].astype(np.float64)**2))) for i in starts)


def probe(pcm, lo, hi, ref):
    # Missing context is unknown, never silently padded or clamped.
    if not 0 <= lo < hi <= len(pcm):
        return None
    return stats(pcm[lo:hi], ref)


def extract_features(pcm, offset, anchors, candidates):
    """Pure feature extraction, no labels, manifest references, or sample ID."""
    validate_pcm(pcm)
    require(type(offset) is int and offset >= 0, 'Invalid PCM offset')
    require(bool(anchors) and all(type(a) is int and offset <= a < offset+len(pcm) for a in anchors)
            and anchors == sorted(anchors), 'Invalid anchor sequence')
    ref = peak_rms(pcm)
    rows = []
    seen = set()
    for c in candidates:
        lo, hi = c['start_sample'], c['end_sample_exclusive']
        require(type(lo) is int and type(hi) is int and offset <= lo <= anchors[0] <= anchors[-1] < hi <= offset+len(pcm), 'Invalid candidate hull')
        require((lo,hi) not in seen, 'Duplicate candidate span'); seen.add((lo,hi))
        a,b = lo-offset,hi-offset
        probes = {}
        for ms in PROBE_MS:
            n = ms*RATE//1000
            probes[str(ms)] = dict(head_inside=probe(pcm,a,a+n,ref) if a+n<=b else None,
                                  head_outside=probe(pcm,a-n,a,ref),
                                  tail_inside=probe(pcm,b-n,b,ref) if b-n>=a else None,
                                  tail_outside=probe(pcm,b,b+n,ref))
        rows.append(dict(candidate_id=c['candidate_id'], start_sample=lo, end_sample_exclusive=hi,
                         duration_ms=(hi-lo)*1000/RATE,
                         leading_anchor_margin_ms=(anchors[0]-lo)*1000/RATE,
                         trailing_anchor_margin_ms=(hi-anchors[-1])*1000/RATE,
                         window_peak_rms=ref, boundary_probes=probes,
                         generation_method=c['generation_method'], source_thresholds=c['source_mapping']['source_thresholds'],
                         anchor_coverage_risk=c['anchor_coverage_risk'], adjacent_region_risk=c['adjacent_region_risk']))
    # Pairwise nested spans: measure exactly the newly included samples, including gaps.
    pairs=[]
    for small in rows:
        for large in rows:
            a,b=small['start_sample'],small['end_sample_exclusive']
            c,d=large['start_sample'],large['end_sample_exclusive']
            if c<=a<b<=d and (a,b)!=(c,d):
                pairs.append(dict(inner=small['candidate_id'],outer=large['candidate_id'],
                                  added_head_ms=(a-c)*1000/RATE,added_tail_ms=(d-b)*1000/RATE,
                                  added_head=probe(pcm,c-offset,a-offset,ref),added_tail=probe(pcm,b-offset,d-offset,ref)))
    return dict(features=rows,nested_pairs=pairs)


def verify_wav(path, candidate, pcm):
    require(file_digest(path)==candidate['wav_sha256'], f'WAV digest mismatch: {path}')
    require(pcm_digest(pcm)==candidate['float32_pcm_sha256'], 'Candidate float32 PCM mismatch')
    require(len(pcm)==candidate['duration_samples']==candidate['frames'], 'Candidate length mismatch')
    require(candidate['sample_rate']==RATE and candidate['channels']==1 and candidate['sample_width']==2, 'Candidate format mismatch')
    raw=(np.clip(pcm,-1,1)*32767).astype('<i2').tobytes()
    with wave.open(str(path),'rb') as f:
        require((f.getnchannels(),f.getsampwidth(),f.getframerate(),f.getnframes())==(1,2,RATE,len(pcm)), 'WAV header mismatch')
        require(f.readframes(len(pcm)+1)==raw, 'WAV PCM mismatch')


def bind_reviews(report, review, report_sha):
    require(review.get('schema')=='round27a_manual_candidate_review_v1', 'Unknown review schema')
    require(review.get('candidate_report_sha256')==report_sha and review.get('manifest_sha256')==report['manifest_sha256'], 'Review not bound to candidate report')
    expected={}
    for s in report['samples']:
        for c in s['candidates']:
            key=(s['sample_id'],c['candidate_id'])
            require(key not in expected, 'Duplicate candidate identity'); expected[key]=c
    require(len(expected)==report['candidate_count']==review['expected_candidate_count']==review['verified_count']==review['reviewed_count'], 'Incomplete review counts')
    labels={}
    for r in review['candidates']:
        key=(r['sample_id'],r['candidate_id'])
        require(key in expected and key not in labels, 'Unexpected or duplicate review row')
        c=expected[key]
        require(r['integrity']=='OK' and r['review_status']=='REVIEWED', 'Unverified review row')
        require(r['actual_wav_sha256']==r['expected_wav_sha256']==c['wav_sha256'], 'Review WAV hash mismatch')
        for k in ('audio_path','start_sample','end_sample_exclusive','frames','duration_ms'):
            require(r[k]==c[k], f'Review {k} mismatch')
        require(r['span_completeness'] in ('complete','truncated_start','truncated_end','truncated_both','partial_target','uncertain','unknown') and r['extra_speech'] in ('yes','no','uncertain','unknown'), 'Unknown review label')
        labels[key]={k:r[k] for k in ('span_completeness','extra_speech','notes')}
    require(set(labels)==set(expected), 'Missing review rows')
    return labels


def run(root, report_path, review_path, output_path):
    root=Path(root).resolve(); report_path=Path(report_path).resolve(); review_path=Path(review_path).resolve(); output_path=Path(output_path).resolve()
    report_sha=file_digest(report_path); review_sha=file_digest(review_path)
    report=json.loads(report_path.read_text()); review=json.loads(review_path.read_text())
    require(report.get('scope')=='exploratory_recovery_candidate_generation' and report.get('status')=='OK' and report.get('manifest_and_preflight_unchanged') is True, 'Unaccepted candidate report')
    manifest=root/MANIFEST; manifest_sha=file_digest(manifest)
    require(manifest_sha==report['manifest_sha256'], 'Manifest mismatch')
    preflight_path=Path(report['preflight_path']); preflight_sha=file_digest(preflight_path)
    require(preflight_sha==report['preflight_sha256'], 'Preflight report mismatch')
    preflight=json.loads(preflight_path.read_text())
    require(preflight.get('status')=='OK' and preflight.get('manifest_sha256')==manifest_sha, 'Unaccepted preflight')
    previous={s['sample_id']:s for s in preflight['samples']}
    require(len(previous)==len(preflight['samples'])==len(report['samples']) and set(previous)=={s['sample_id'] for s in report['samples']}, 'Sample scope mismatch')
    labels=bind_reviews(report,review,report_sha)
    cache=PCMCache(); results=[]
    for s in report['samples']:
        sid=s['sample_id']; p=s['pcm_preflight']; compare_preflight(previous[sid],p)
        require(s['status']=='OK', 'Candidate sample not OK')
        check_hashes(p['historical_evidence_sha256'])
        pcm,source_sha,full_sha=cache.get(p['source_audio'])
        require(source_sha==p['source_sha256'] and full_sha==p['full_pcm_sha256'] and len(pcm)==p['total_pcm_samples'], 'Source PCM changed')
        offset=p['window_start_sample']; local=slice_pcm(pcm,offset,p['window_end_sample'])
        require(pcm_digest(local)==p['window_pcm_sha256'] and len(local)==p['actual_window_samples'], 'Window PCM changed')
        anchors=[a['global_sample'] for a in p['anchors']]
        require(anchors==s['anchor_samples'], 'Candidate anchor mismatch')
        features=extract_features(local,offset,anchors,s['candidates'])
        for c in s['candidates']:
            path=(report_path.parent/c['audio_path']).resolve()
            require(path.is_relative_to(report_path.parent),'WAV outside run directory')
            verify_wav(path,c,slice_pcm(local,c['start_sample']-offset,c['end_sample_exclusive']-offset))
        # Label join occurs only after feature extraction and WAV verification.
        results.append(dict(sample_id=sid, **features, labels={c['candidate_id']:labels[sid,c['candidate_id']] for c in s['candidates']}))
        print(f'{sid}: {len(features["features"])} candidates, {len(features["nested_pairs"])} nested pairs',flush=True)
    require(all(file_digest(path)==digest for path,digest in ((manifest,manifest_sha),(preflight_path,preflight_sha),(report_path,report_sha),(review_path,review_sha))), 'Input changed during diagnostics')
    for s in report['samples']:
        p=s['pcm_preflight']; check_hashes(p['historical_evidence_sha256']); require(file_digest(p['source_audio'])==p['source_sha256'],'Recording changed during diagnostics')
        for c in s['candidates']:
            require(file_digest(report_path.parent/c['audio_path'])==c['wav_sha256'],'WAV changed during diagnostics')
    out=dict(scope='round28a_exploratory_feature_diagnostics_no_scoring',status='OK',candidate_report_sha256=report_sha,manual_review_sha256=review_sha,manifest_sha256=manifest_sha,preflight_sha256=preflight_sha,probe_ms=list(PROBE_MS),unique_full_decodes=len(cache.items),samples=results)
    output_path.parent.mkdir(parents=True,exist_ok=True)
    with output_path.open('x',encoding='utf-8') as f:
        json.dump(out,f,ensure_ascii=False,indent=2,allow_nan=False); f.write('\n')
    print(f'Report: {output_path}',flush=True)
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path.cwd()); parser.add_argument('--candidates',type=Path,required=True)
    parser.add_argument('--review',type=Path,required=True); parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    try:
        run(args.root,args.candidates,args.review,args.output); return 0
    except (PreflightError,OSError,ValueError,KeyError,TypeError,wave.Error,subprocess.SubprocessError) as exc:
        print(f'Diagnostics refused: {exc}',file=sys.stderr); return 1


if __name__=='__main__':
    raise SystemExit(main())
