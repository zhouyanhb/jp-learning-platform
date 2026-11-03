"""Exploratory masked-model scoring; never changes formal transcripts.

Compare simultaneous-mask geometric mean with tokenwise pseudo-log-likelihood.
Only compute PLL when independent prefix/target/suffix tokenization exactly
reconstructs full-sentence tokenization, and record every excluded case.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import time

from jp_learning_platform.infrastructure.homophone_resolver import (
    BertMaskedLanguageHomophoneCandidateGenerator, HomophoneTarget,
)

CONTROLS = ((40, 'volunteering'), (57, 'hotel_event'), (80, 'presentation'),
            (90, 'furniture'), (113, 'recruitment'), (121, 'honey'),
            (134, 'picture_books'), (145, 'storytelling'), (154, 'electricity'),
            (170, 'meeting'), (206, 'ski_trip'), (215, 'food_court'),
            (236, 'exercise'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def score_pll(tokenizer, model, torch, text, target, replacement):
    """PLL over target tokens in the realized text, with exact token alignment."""
    before, after = text[:target.start], text[target.end:]
    realized = before + replacement + after
    prefix = tokenizer.encode(before, add_special_tokens=False)
    piece = tokenizer.encode(replacement, add_special_tokens=False)
    suffix = tokenizer.encode(after, add_special_tokens=False)
    full = tokenizer.encode(realized, add_special_tokens=False)
    result = {'tokens': tokenizer.convert_ids_to_tokens(piece), 'token_count': len(piece),
              'alignment': 'exact' if prefix + piece + suffix == full else 'mismatch',
              'sum_log_probability': None, 'mean_log_probability': None,
              'token_log_probabilities': None}
    if not piece or tokenizer.unk_token_id in piece:
        result['status'] = 'empty_or_unknown_token'
        return result
    if result['alignment'] != 'exact':
        result['status'] = 'token_boundary_mismatch'
        return result
    full_special = tokenizer.build_inputs_with_special_tokens(full)
    if len(full_special) != len(full) + 2 or full_special[1:-1] != full:
        result['status'] = 'unsupported_special_tokens'
        return result
    if len(full_special) > model.config.max_position_embeddings:
        result['status'] = 'context_too_long'
        return result
    inputs = []
    offsets = []
    for n in range(len(piece)):
        masked = list(full_special)
        offset = 1 + len(prefix) + n
        masked[offset] = tokenizer.mask_token_id
        inputs.append(masked)
        offsets.append(offset)
    ids = torch.tensor(inputs, dtype=torch.long)
    with torch.no_grad():
        logits = model(input_ids=ids, attention_mask=torch.ones_like(ids)).logits
        probs = torch.log_softmax(logits, dim=-1)
        values = [float(probs[i, offset, piece[i]].item()) for i, offset in enumerate(offsets)]
    result.update(status='scored', sum_log_probability=sum(values),
                  mean_log_probability=sum(values) / len(values), token_log_probabilities=values)
    return result


def contexts_for(case, segments, controls=CONTROLS):
    """Five topic-diverse, separated control texts; deterministic, not random sampling."""
    pos = case['segment']
    target, candidate = case['target_surface'], case['candidate']
    pool = []
    for n, topic in controls:
        if n not in segments or abs(n-pos) < 22:
            continue
        text = segments[n]['sentences'][0]['text']
        if target in text or candidate in text:
            continue
        pool.append({'name': f'control_{n}', 'segment': n, 'topic': topic, 'prefix': text})
    # Stable shuffle spreads chosen topics and lengths across the fixed pool.
    random.Random(pos * 1000 + case['start_char']).shuffle(pool)
    if len(pool) < 5:
        raise ValueError(f'Fewer than five controls for {case["id"]}')
    out = [{'name': 'baseline', 'segment': None, 'topic': None, 'prefix': ''}, *pool[:5]]
    if pos == 128 and 123 in segments and 124 in segments:
        text = segments[123]['sentences'][0]['text'] + '。' + segments[124]['sentences'][0]['text']
        out.append({'name': 'related', 'segment': [123, 124], 'topic': 'honey', 'prefix': text})
    return out


def shared_fragments(prefix, text):
    """Record exact multi-character overlaps without claiming semantic relevance."""
    return sorted({text[i:j] for i in range(len(text)) for j in range(i + 2, len(text) + 1)
                   if text[i:j] in prefix}, key=lambda value: (-len(value), value))


def run(dataset, source, model_id):
    import transformers
    from jp_learning_platform.infrastructure.analysis_environment import sudachi_environment_identity
    segments = {s['position']: s for s in source['context']['document']['segments']}
    generator = BertMaskedLanguageHomophoneCandidateGenerator(model_id=model_id, device='cpu', top_k=80)
    tokenizer, model, torch = generator._load_model()
    model.eval()
    result = []
    calls = {'simultaneous_mask': 0, 'pll_model_batches': 0, 'pll_token_masks': 0}
    started = time.monotonic()
    for case in dataset['cases']:
        source_sentence = segments[case['segment']]['sentences'][case['sentence_index']]['text']
        if source_sentence != case['source_sentence'] or source_sentence[case['start_char']:case['end_char']] != case['target_surface']:
            raise ValueError(f'Source mismatch: {case["id"]}')
        for control in contexts_for(case, segments):
            prefix = control['prefix']
            text = (prefix + '。' if prefix else '') + source_sentence
            shift = len(prefix) + 1 if prefix else 0
            target = HomophoneTarget(case['target_surface'], '', (), case['start_char'] + shift, case['end_char'] + shift)
            if text[target.start:target.end] != target.text:
                raise ValueError(f'Invalid target shift: {case["id"]}')
            row = {'case_id': case['id'], 'label': case['label'], 'context_kind': control['name'],
                   'context_segment': control['segment'], 'context_topic': control['topic'],
                   'context_prefix': prefix, 'scoring_sentence': text, 'target_start': target.start,
                   'exact_lexical_overlap': bool(prefix and (target.text in prefix or case['candidate'] in prefix)),
                   'shared_target_fragments': shared_fragments(prefix, target.text),
                   'shared_candidate_fragments': shared_fragments(prefix, case['candidate']),
                   'results': {}}
            for candidate in (target.text, case['candidate']):
                tokens = tokenizer.encode(candidate, add_special_tokens=False)
                item = {'simultaneous_status': 'not_run', 'simultaneous_score': None,
                        'tokens': tokenizer.convert_ids_to_tokens(tokens), 'token_count': len(tokens)}
                if not tokens or tokenizer.unk_token_id in tokens:
                    item['simultaneous_status'] = 'empty_or_unknown_token'
                else:
                    try:
                        item['simultaneous_score'] = generator.score_for(text, target, candidate)
                        calls['simultaneous_mask'] += 1
                        item['simultaneous_status'] = 'scored' if item['simultaneous_score'] is not None else 'unavailable'
                    except (ValueError, RuntimeError, IndexError) as error:
                        item['simultaneous_status'] = 'error'
                        item['error_type'] = type(error).__name__
                pll = score_pll(tokenizer, model, torch, text, target, candidate)
                if pll['status'] == 'scored':
                    calls['pll_model_batches'] += 1
                    calls['pll_token_masks'] += pll['token_count']
                item['pll'] = pll
                row['results'][candidate] = item
            result.append(row)
    return {'protocol': 'Simultaneous-mask existing geometric-mean score and tokenwise PLL in realized text; same model, source sentence and candidates; no threshold, no dependency verification, no auto-correction.',
            'model_id': model_id, 'model_commit': getattr(model.config, '_commit_hash', None),
            'tokenizer_name': tokenizer.name_or_path, 'transformers_version': transformers.__version__,
            'torch_version': str(torch.__version__), 'sudachi_environment': sudachi_environment_identity(),
            'context_basis': 'saved input before homophone correction',
            'controls': [{'segment': n, 'topic': topic} for n, topic in CONTROLS],
            'control_caveat': 'Fixed controls from one recording, separated by segment distance and excluding exact target/candidate strings; not proven independent or unrelated, and not a population noise estimate.',
            'score_caveat': 'Unequal token counts and changed tokenization affect both methods; score differences are not calibrated replacement probabilities.',
            'model_calls': calls, 'elapsed_seconds': time.monotonic()-started, 'cases': result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--model-id', default='tohoku-nlp/bert-base-japanese-v3')
    args = parser.parse_args()
    dataset = json.loads(args.dataset.read_text())
    source = json.loads(args.source.read_text())
    if dataset['source_sha256'] != digest(args.source):
        parser.error('Source artifact differs from the cohort provenance')
    if args.output.exists():
        parser.error('Output already exists')
    result = run(dataset, source, args.model_id)
    result['dataset'] = str(args.dataset)
    result['dataset_sha256'] = digest(args.dataset)
    result['source_sha256'] = digest(args.source)
    result['experiment_sha256'] = digest(Path(__file__))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print(f"Wrote {args.output}; {len(result['cases'])} context cases; calls {result['model_calls']}")


if __name__ == '__main__':
    main()
