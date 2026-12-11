"""Local cut review. Run from the repository root inside the deny-network profile."""
import argparse
import errno
import hashlib
import importlib.metadata
import json
import socket
from pathlib import Path

MANIFEST = Path(__file__).with_name('manifest.json')
PREP = Path('data/diagnostic_records/2026-11-10/cut-review-freeze-preparation')
FIXED = PREP.parent / 'cut-review-stage-b/fixed-case-checks.json'


def read(path):
    return json.loads(Path(path).read_text())


def digest(path):
    with Path(path).open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def verify(path, expected):
    if digest(path) != expected:
        raise ValueError(f'SHA-256 mismatch: {path}')


def verify_network():
    operations = (
        lambda sock: sock.bind(('127.0.0.1', 0)),
        lambda sock: sock.connect(('192.0.2.1', 443)),
    )
    for operation in operations:
        with socket.socket() as sock:
            sock.settimeout(2)
            try:
                operation(sock)
            except OSError as error:
                if error.errno in (errno.EACCES, errno.EPERM):
                    continue
                raise
            raise RuntimeError('Network operation was permitted')


def parse(raw, request, schema):
    try:
        fields = json.loads(raw, object_pairs_hook=unique_fields)
        if (isinstance(fields, dict)
                and set(fields) == set(schema['required'])
                and fields['cut_id'] == request['cut_id']
                and type(fields['offset']) is int
                and fields['offset'] == request['offset']
                and fields['label'] in schema['properties']['label']['enum']
                and all(isinstance(fields[key], str) for key in ('reason', 'connection_type'))):
            return fields
    except (ValueError, TypeError):
        pass
    return None


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('Duplicate JSON fields')
    return fields


def summarize(cuts, thresholds):
    complete = [cut for cut in cuts if len(cut['calls']) == 3]
    labels = {}
    identical = 0
    for cut in complete:
        votes = [call['parsed']['label'] if call['parsed'] else None for call in cut['calls']]
        if votes[0] is not None and votes.count(votes[0]) == 3:
            label = votes[0]
            identical += 1
        else:
            label = 'invalid' if votes == [None] * 3 else 'unknown'
        labels[cut['cut_id']] = label
    calls = [call for cut in cuts for call in cut['calls']]
    invalid = sum(call['parsed'] is None for call in calls)
    unknown = sum(label == 'unknown' for label in labels.values())
    missed = sum(cut['group'] == 'M' and labels[cut['cut_id']] != 'suspected_broken' for cut in complete)
    false_marks = sum(cut['group'] == 'C' and labels[cut['cut_id']] == 'suspected_broken' for cut in complete)
    metrics = dict(calls=len(calls), complete_cuts=len(complete), invalid_calls=invalid,
                   unknown_cuts=unknown, invalid_cuts=sum(x == 'invalid' for x in labels.values()),
                   identical_valid_cuts=identical, M_misses=missed, C_false_marks=false_marks)
    failures = []
    if missed > thresholds['M_allowed_misses']:
        failures.append('M_misses')
    if false_marks > thresholds['C_allowed_suspected_broken']:
        failures.append('C_false_marks')
    if len(complete) == 66:
        checks = {
            'invalid_call_rate': invalid / len(calls) > thresholds['raw_invalid_call_rate_stop_above'],
            'unknown_cut_rate': unknown / len(complete) > thresholds['aggregate_unknown_cut_rate_stop_above'],
            'agreement': identical / len(complete) < thresholds['three_valid_identical_label_fraction_stop_below'],
        }
        failures.extend(name for name, failed in checks.items() if failed)
    return dict(labels=labels, metrics=metrics, failures=failures)


def execute(requests, groups, generate, config, output):
    output.mkdir()
    cuts = []
    status = 'interrupted'
    error = None
    try:
        with (output / 'calls.jsonl').open('x', encoding='utf-8') as journal:
            for request in requests:
                cut_id = request['cut_id']
                cut = dict(cut_id=cut_id, group=groups.get(cut_id), calls=[])
                cuts.append(cut)
                for repeat in range(1, config['repeats'] + 1):
                    raw = generate(request)
                    call = dict(cut_id=cut_id, repeat=repeat, raw=raw,
                                parsed=parse(raw, request, config['schema']))
                    journal.write(json.dumps(call, ensure_ascii=False) + '\n')
                    journal.flush()
                    cut['calls'].append(call)
                if summarize(cuts, config['thresholds'])['failures']:
                    status = 'failed'
                    break
            else:
                status = 'completed'
    except BaseException as exc:
        error = repr(exc)
        raise
    finally:
        summary = summarize(cuts, config['thresholds'])
        summary.update(status=status, error=error, manifest_sha256=digest(MANIFEST))
        (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    return summary


def prepare_model(config, requests):
    verify_network()
    from llama_cpp import Llama, LlamaGrammar
    from jinja2 import Environment
    model = Llama(model_path=config['model_path'], **config['load'])
    template = Environment().from_string((PREP / 'chat-template.jinja').read_text())
    system = Path(config['prompt']).read_text()
    tokenized = {}
    for request in requests:
        offset = request['offset']
        current = request['current_text']
        payload = dict(request, cut_left=current[:offset], cut_right=current[offset:])
        messages = [{'role': 'system', 'content': system},
                    {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]
        prompt = template.render(messages=messages, add_generation_prompt=True, tools=None)
        tokens = model.tokenize(prompt.encode(), add_bos=False, special=True)
        if len(tokens) + config['generation']['max_tokens'] > config['load']['n_ctx']:
            raise ValueError(f'Context budget exceeded: {request["cut_id"]}')
        tokenized[request['cut_id']] = tokens
    longest = max(map(len, tokenized.values()))
    if longest != config['longest_prompt']['tokens']:
        raise ValueError(f'Token budget changed: {longest}')

    def generate(request):
        model.reset()
        grammar = LlamaGrammar.from_json_schema(json.dumps(config['schema']), verbose=False)
        return model.create_completion(tokenized[request['cut_id']], grammar=grammar,
                                       stop=config['stop'], **config['generation'])['choices'][0]['text']
    return generate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    verify(MANIFEST, args.manifest_sha256)
    config = read(MANIFEST)
    for path, expected in config['files'].items():
        verify(path, expected)
    verify(config['model_path'], config['model_sha256'])
    if importlib.metadata.version('llama-cpp-python') != config['runtime_version']:
        raise ValueError('Runtime version differs from manifest')
    if args.output is None:
        print('Frozen inputs verified')
        return
    if config['status'] != 'frozen':
        raise ValueError('Manifest is still a freeze candidate')
    if args.output.resolve() != Path(config['output']).resolve():
        raise ValueError('Use the registered single-attempt output directory')
    if args.output.exists():
        raise FileExistsError(args.output)
    requests = read(PREP / 'request-data-draft.json')
    if len(requests) != 66 or len({item['cut_id'] for item in requests}) != 66:
        raise ValueError('Expected 66 unique requests')
    fixed = {row['id']: row['set'] for row in read(FIXED) if row['included']}
    groups = {row['cut_id']: fixed[row['stage_b_id']] for row in read(PREP / 'request-id-map.json')
              if row['stage_b_id'] in fixed}
    if len(groups) != 6 or any(
            (request['cut_id'] in groups) != (index < 6)
            for index, request in enumerate(requests)):
        raise ValueError('The six fixed cases must precede the random pool')
    try:
        generate = prepare_model(config, requests)
    except BaseException as exc:
        args.output.mkdir()
        (args.output / 'summary.json').write_text(json.dumps(dict(
            status='preflight_failed', error=repr(exc), calls=0,
            manifest_sha256=digest(MANIFEST)), indent=2) + '\n')
        raise
    summary = execute(requests, groups, generate, config, args.output)
    if summary['status'] != 'completed':
        raise SystemExit(2)


if __name__ == '__main__':
    main()
