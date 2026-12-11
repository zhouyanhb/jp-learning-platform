"""Compare frozen audio-only predictions with separate development labels."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def evaluate(predictions, labels, inputs):
    expected = {c['id']: c for c in labels['cases']}
    source = {c['id']: c for c in inputs['cases']}
    rows = []
    counts = dict(cases=0, matching=0, conflicting=0, uncertain=0)
    if set(expected) != {c['id'] for c in predictions['cases']} or set(expected) != set(source):
        raise ValueError('Prediction, input and evaluation IDs must match exactly')
    for case in predictions['cases']:
        label = expected[case['id']]
        truth, actual = label['expected_relation'], case['relation']
        if truth not in {'same', 'different'} or actual not in {'same', 'different', 'uncertain'}:
            raise ValueError('Invalid speaker relation')
        status = 'uncertain' if actual == 'uncertain' else 'matching' if actual == truth else 'conflicting'
        counts['cases'] += 1
        counts[status] += 1
        inputs_case = source[case['id']]
        shortest = min(inputs_case[key][1] - inputs_case[key][0]
                       for key in ('left_range', 'right_range'))
        rows.append(dict(id=case['id'], original_id=label['original_id'],
                         expected=truth, predicted=actual, status=status,
                         shortest_target_seconds=round(shortest, 6),
                         context_observations=case['observations']))
    return dict(scope='Counts on selected, previously seen development cases only; '
                       'not accuracy, generalization, or readiness for production.',
                counts=counts, cases=rows, production_modified=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('predictions', type=Path)
    p.add_argument('labels', type=Path)
    p.add_argument('audio_input', type=Path)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    result = evaluate(*(json.loads(path.read_text()) for path in (
        args.predictions, args.labels, args.audio_input)))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(result['counts'])
    for c in result['cases']:
        print(c['id'], c['original_id'], c['expected'], c['predicted'], c['status'])


if __name__ == '__main__':
    main()
