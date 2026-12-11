"""Read-only experiment: reuse parsed dictionary rows, not corpus state.

Run with the MFA Python interpreter and PYTHONHASHSEED=0. JOBS is the existing
worker job-list format. Every output/temporary directory must be new.
No production worker is changed. Baseline and cached jobs must use identical
corpora, environment and model files. Profiles measure parallel wall time, not
CPU time. --reuse only avoids parsing the same dictionary file in each child.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time


def install_dictionary_rows_cache(module, dictionary):
    """Keep original ordered immutable rows; other dictionaries use original parser."""
    path = Path(dictionary).resolve()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    original = module.parse_dictionary_file
    started = time.perf_counter()
    rows = tuple(original(path))
    if hashlib.sha256(path.read_bytes()).hexdigest() != before:
        raise ValueError('Dictionary changed while preparing cache')
    if any(not isinstance(row, tuple) or not isinstance(row[1], tuple) for row in rows):
        raise ValueError('Parser rows must be immutable tuples')

    def parse(candidate):
        if Path(candidate).resolve() == path:
            return iter(rows)
        return original(candidate)

    module.parse_dictionary_file = parse
    return dict(sha256=before, rows=len(rows), preparation_seconds=time.perf_counter()-started)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('jobs', type=Path)
    parser.add_argument('--reuse', action='store_true')
    parser.add_argument('--report', required=True, type=Path)
    args = parser.parse_args()
    if args.report.exists():
        parser.error('report already exists')
    if os.environ.get('PYTHONHASHSEED') != '0':
        parser.error('launch interpreter with PYTHONHASHSEED=0')
    jobs = json.loads(args.jobs.read_text(encoding='utf-8'))
    for job in jobs:
        if Path(job['output']).exists() or Path(job['temporary']).exists():
            parser.error('output and temporary paths must be new')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    from jp_learning_platform.workflow import _mfa_onset_worker as worker
    root = Path(os.environ['MFA_ROOT_DIR'])
    started = time.perf_counter()
    cli = worker._preload_models()
    report = dict(reuse=args.reuse, hash_seed='0')
    if args.reuse:
        from montreal_forced_aligner.dictionary import multispeaker
        report['dictionary_cache'] = install_dictionary_rows_cache(
            multispeaker, root/'pretrained_models/dictionary/japanese_mfa.dict')
    worker._run_jobs(jobs, root, cli)
    report['elapsed_seconds'] = time.perf_counter()-started
    report['jobs'] = [dict(corpus=job['corpus'], profile=json.loads(
        (Path(job['temporary'])/'timing.json').read_text(encoding='utf-8'))) for job in jobs]
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open('x', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
