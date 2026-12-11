"""Replay the saved quotation diagnostics from registered inputs.

From the repository root, run:
    PYTHONPATH=src .venv/bin/python -m experiments.replay_quotation_span_checks --output-dir output/quotation-span-replay
"""
import argparse
from collections import defaultdict
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import shlex
import sys

from jp_learning_platform.infrastructure.japanese_display_syntax import _pipeline

REGISTRATION = Path('docs/cut-review-current-cuts-preparation-2026-11-10/registration.json')
STAGE_B = Path('data/diagnostic_records/2026-11-10/cut-review-stage-b/builder-text-output.json')
FIXTURE = Path('data/subtitle_display_regressions/quotation_boundary_expectations.json')
REFERENCE = Path('data/diagnostic_records/2026-11-11/quotation-span-check')
REPORTERS = {'言う', 'いう', '感じる', '思う', '聞く', '考える'}
CLAUSE_RELATIONS = {'advcl', 'ccomp'}
MARKERS = {'と', 'って'}
MARKER_TAGS = {('case', 'ADP'), ('mark', 'PART')}
TAIL_RELATIONS = {'aux', 'fixed'}
TAIL_CONNECTIVE = ('mark', 'て')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def key(row):
    return row['recording'], row['segment'], row['sentence_index']


def marked(text, offset):
    return text[:offset] + '｜' + text[offset:]


def contains(spans, offset, end='end'):
    return any(span['start'] < offset < span[end] for span in spans)


def tail_token(token):
    return token.dep_ in TAIL_RELATIONS or (token.dep_, token.text) == TAIL_CONNECTIVE


def extract(doc):
    by_offset = {token.idx: token for token in doc}
    for clause in doc:
        reporter = clause.head
        if clause.dep_ not in CLAUSE_RELATIONS or reporter.lemma_ not in REPORTERS:
            continue
        for marker in clause.children:
            if (marker.text not in MARKERS or (marker.dep_, marker.pos_) not in MARKER_TAGS
                    or not clause.idx < marker.idx < reporter.idx):
                continue
            start = min(token.idx for token in clause.subtree)
            descendants = {reporter}
            frontier = [reporter]
            while frontier:
                parent = frontier.pop()
                for token in parent.children:
                    if token not in descendants and token.idx >= parent.idx and tail_token(token):
                        descendants.add(token)
                        frontier.append(token)
            old_end = max(token.idx + len(token.text) for token in descendants)
            contiguous = {reporter}
            end = reporter.idx + len(reporter.text)
            while (token := by_offset.get(end)) is not None and token.head in contiguous and tail_token(token):
                contiguous.add(token)
                end += len(token.text)
            yield clause, marker, start, old_end, end


def group_by_reporter(spans):
    groups = defaultdict(list)
    for span in spans:
        groups[span['head']].append(span)
    return [dict(head=head, start=min(x['start'] for x in group), end=max(x['end'] for x in group))
            for head, group in groups.items()]


def replay(rows, original, overlap, docs):
    results, right, overlaps = [], [], []
    for prior in original:
        identity = key(prior)
        row, doc = rows[identity], docs[identity]
        text, offset = row['text'], prior['offset']
        spans, ranges = [], []
        for clause, _, start, old_end, end in extract(doc):
            reporter = clause.head
            spans.append(dict(start=start, end=old_end, text=text[start:old_end],
                              reporter=reporter.text, lemma=reporter.lemma_, relation=clause.dep_))
            ranges.append(dict(start=start, old_end=old_end, contiguous_end=end,
                               retained=text[start:end], removed=text[end:old_end]))
        results.append(dict(prior, marked=marked(text, offset), spans=spans,
                            protected=contains(spans, offset)))
        rec, seg, index = identity
        right.append(dict(recording=rec, segment=seg, sentence_index=index, target=offset,
                          ranges=ranges, actual_cuts=[
                              dict(offset=c['offset'], protected=contains(ranges, c['offset'], 'contiguous_end'))
                              for c in row['cuts']]))
    for prior in overlap:
        identity = tuple(prior['key'])
        row, doc = rows[identity], docs[identity]
        text = row['text']
        spans = [dict(start=start, end=end, head=clause.head.idx, marker=marker.idx,
                      text=text[start:end]) for clause, marker, start, _, end in extract(doc)]
        groups = group_by_reporter(spans)
        envelope = ([dict(start=min(s['start'] for s in spans), end=max(s['end'] for s in spans))]
                    if spans else [])
        cuts = [dict(offset=c['offset'], marked=marked(text, c['offset']),
                     same_head_cover=contains(groups, c['offset']),
                     all_heads_envelope_cover=contains(envelope, c['offset'])) for c in row['cuts']]
        item = dict(key=list(identity), spans=spans, grouped=groups, cuts=cuts, marker_tokens=[
            dict(offset=t.idx, text=t.text, dep=t.dep_, pos=t.pos_, head=t.head.text)
            for t in doc if t.text in MARKERS | {'とか'}])
        if 'confirmed_turn_offset' in prior:
            offset = prior['confirmed_turn_offset']
            item.update(confirmed_turn_offset=offset, confirmed_turn_covered=contains(groups, offset))
        overlaps.append(item)
    return {'results.json': results, 'right-edge-check.json': right, 'overlap-check.json': overlaps}


def compare_layer(name, old, new, project):
    return [dict(file=name, row=i, previous=project(a), replayed=project(b))
            for i, (a, b) in enumerate(zip(old, new, strict=True), 1) if project(a) != project(b)]


def check_expectations(cases, docs):
    results = []
    for case in cases:
        identity = key(case)
        spans = [{'start': start, 'end': end}
                 for _, _, start, _, end in extract(docs[identity])]
        offset = case['offset']
        protected = contains(spans, offset)
        item = dict(case=list(identity), offset=offset, status=case['status'],
                    protected=protected, spans=spans)
        if case['status'] == 'diagnostic_outside_span':
            item['matches_observation'] = protected == case['expect_quotation_protection']
        else:
            item['matches_expectation'] = protected == case['expect_quotation_protection']
        if 'rejected_span' in case:
            item['rejected_span_present'] = any(
                [span['start'], span['end']] == case['rejected_span'] for span in spans)
        results.append(item)
    return results


def load_inputs(fixture):
    previous = {name: read(REFERENCE / name) for name in ('results.json', 'right-edge-check.json', 'overlap-check.json')}
    original, right, overlap = previous.values()
    cases = read(fixture)['cases'] if fixture is not None else []
    identities = ({key(row) for row in original} | {tuple(row['key']) for row in overlap}
                  | {key(case) for case in cases})
    rows = {key(row): row for row in read(STAGE_B) if key(row) in identities}
    stage_manifest = read(STAGE_B.with_name('manifest.json'))
    if sha(STAGE_B) != stage_manifest['outputs'][STAGE_B.name]:
        raise ValueError('Stage B output digest differs from its manifest')
    inputs = []
    verified = set()
    for entry in read(REGISTRATION)['inputs']:
        rec = entry['recording']
        if rec not in {identity[0] for identity in identities}:
            continue
        path = Path(entry['prebuilder_input'])
        digest = sha(path)
        if digest != entry['sha256']:
            raise ValueError(f'Registered input digest differs: {path}')
        inputs.append(dict(recording=rec, path=str(path), sha256=digest))
        for segment in read(path)['context']['document']['segments']:
            for index, sentence in enumerate(segment.get('sentences', [])):
                identity = rec, segment['position'], index
                if identity in identities:
                    if rows[identity]['text'] != sentence['text'] or identity in verified:
                        raise ValueError(f'Text differs or sentence identity is duplicated: {identity}')
                    verified.add(identity)
    if verified != identities:
        raise ValueError(f'Missing registered sentences: {sorted(identities - verified)}')
    input_differences = []
    for prior in original:
        row = rows[key(prior)]
        if prior['marked'] != marked(row['text'], prior['offset']) or prior['offset'] not in [c['offset'] for c in row['cuts']]:
            input_differences.append(dict(case=list(key(prior)), offset=prior['offset']))
    for prior in right:
        if [c['offset'] for c in prior['actual_cuts']] != [c['offset'] for c in rows[key(prior)]['cuts']]:
            input_differences.append(dict(case=list(key(prior)), field='saved_cut_offsets'))
    for prior in overlap:
        row = rows[tuple(prior['key'])]
        expected = [(c['offset'], c['marked']) for c in prior['cuts']]
        actual = [(c['offset'], marked(row['text'], c['offset'])) for c in row['cuts']]
        if actual != expected:
            input_differences.append(dict(case=prior['key'], field='marked_cuts'))
    for case in cases:
        if case['text'] != rows[key(case)]['text'] or not 0 < case['offset'] < len(case['text']):
            input_differences.append(dict(case=list(key(case)), field='fixture_text_or_offset'))
    return previous, rows, cases, inputs, input_differences


def write_json(path, payload):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    fixtures = parser.add_mutually_exclusive_group()
    fixtures.add_argument('--fixture', type=Path, default=FIXTURE)
    fixtures.add_argument('--skip-fixture', action='store_true')
    args = parser.parse_args(argv)
    if args.output_dir.exists():
        parser.error('Output directory must be new')
    fixture = None if args.skip_fixture else args.fixture
    metadata = dict(command=shlex.join([sys.executable, *sys.argv]))
    try:
        previous, rows, cases, inputs, input_differences = load_inputs(fixture)
        metadata.update(inputs=inputs, registration_sha256=sha(REGISTRATION),
                        stage_b_sha256=sha(STAGE_B),
                        fixture_sha256=sha(fixture) if fixture is not None else None)
    except (OSError, ValueError, KeyError, TypeError) as error:
        input_differences = [dict(error=type(error).__name__, message=str(error))]
    metadata['comparison'] = dict(text_and_offsets=input_differences)
    if input_differences:
        metadata['comparison'].update(span_endpoints='not_compared', cut_coverage='not_compared')
        metadata['fixture_status'] = 'not_evaluated'
        args.output_dir.mkdir(parents=True)
        write_json(args.output_dir / 'run-metadata.json', metadata)
        print('Input integrity check failed. See run-metadata.json.', file=sys.stderr)
        return 2
    original, _, overlap = previous.values()
    pipeline = _pipeline()
    environment = dict(spacy=version('spacy'), ginza=version('ginza'), model=pipeline.meta['name'],
                       model_version=pipeline.meta['version'], python=sys.version)
    metadata.update(environment=environment,
                    historical_environment={name: 'unknown' for name in environment})
    docs = {k: pipeline(v['text']) for k, v in rows.items()}
    replayed = replay(rows, original, overlap, docs)
    args.output_dir.mkdir(parents=True)
    metadata['fixture_status'] = 'skipped' if fixture is None else 'evaluated'
    if fixture is not None:
        expectations = check_expectations(cases, docs)
        write_json(args.output_dir / 'fixture-expectations.json', expectations)
        metadata['fixture_report'] = 'fixture-expectations.json'
        metadata['fixture_expectation_mismatches'] = sum(
            item.get('matches_expectation') is False for item in expectations)
        print(f"Fixture expectation mismatches: {metadata['fixture_expectation_mismatches']}")
    span_projection = {
        'results.json': lambda r: [(x['start'], x['end']) for x in r['spans']],
        'right-edge-check.json': lambda r: [(x['start'], x['old_end'], x['contiguous_end']) for x in r['ranges']],
        'overlap-check.json': lambda r: [[(x['start'], x['end']) for x in r[k]] for k in ('spans', 'grouped')],
    }
    coverage_projection = {
        'results.json': lambda r: r['protected'],
        'right-edge-check.json': lambda r: r['actual_cuts'],
        'overlap-check.json': lambda r: ([(c['same_head_cover'], c['all_heads_envelope_cover']) for c in r['cuts']],
                                         r.get('confirmed_turn_covered')),
    }
    for layer, projections in [('span_endpoints', span_projection), ('cut_coverage', coverage_projection)]:
        metadata['comparison'][layer] = [diff for n in replayed for diff in
                                         compare_layer(n, previous[n], replayed[n], projections[n])]
    metadata['full_json_match'] = {n: data == previous[n] for n, data in replayed.items()}
    for name, data in replayed.items():
        write_json(args.output_dir / name, data)
    write_json(args.output_dir / 'run-metadata.json', metadata)
    if not all(metadata['full_json_match'].values()):
        print('Replay differences recorded in run-metadata.json', file=sys.stderr)
        return 1
    print('Text, offsets, ranges and coverage match all three saved JSON files.')
    return 0


if __name__ == '__main__':
    try:
        status = main()
    except Exception as error:
        print(f'{type(error).__name__}: {error}', file=sys.stderr)
        status = 3
    raise SystemExit(status)
