"""Experimental whole-word shape-adjective candidate coverage, never auto-correct.

Enumerate bounded single-CJK-character substitutions from tokenizer vocabulary,
validate full dictionary entry and exact sentence tokenization. This deliberate
subset does not cover spelling changes of different lengths or multiple chars.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import unicodedata

from jp_learning_platform.infrastructure.analysis_environment import sudachi_environment_identity
from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer, _normalize_reading


def is_cjk(char):
    return len(char) == 1 and 'CJK UNIFIED IDEOGRAPH' in unicodedata.name(char, '')


def vocabulary_characters(tokenizer):
    return tuple(sorted({surface for token in tokenizer.get_vocab()
                         for surface in [str(token).removeprefix('##')]
                         if is_cjk(surface)}))


def lexical_candidates(surface, reading, characters, lexicon):
    """Return unique exact dictionary matches sharing reading and shape POS."""
    found = {}
    tested = 0
    for position, char in enumerate(surface):
        if not is_cjk(char):
            continue
        for replacement in characters:
            if replacement == char:
                continue
            candidate = surface[:position] + replacement + surface[position + 1:]
            tested += 1
            entries = [entry for entry in lexicon.lookup(candidate)
                       if entry.surface() == candidate
                       and entry.part_of_speech()[0] == '形状詞'
                       and _normalize_reading(entry.reading_form()) == reading]
            if entries:
                found[candidate] = {'dictionary_forms': sorted({str(e.dictionary_form()) for e in entries}),
                                    'dictionary_readings': sorted({_normalize_reading(e.reading_form()) for e in entries}),
                                    'dictionary_pos': sorted({tuple(e.part_of_speech()) for e in entries})}
    return found, tested


def contextualize(text, source, candidate, lexical_evidence, analyzer, tokenizer):
    end = source.start + len(candidate)
    changed = text[:source.start] + candidate + text[source.end:]
    overlaps = [m for m in analyzer.analyze(changed) if m.start < end and m.end > source.start]
    if len(overlaps) != 1 or overlaps[0].start != source.start or overlaps[0].end != end or overlaps[0].surface != candidate:
        return None, 'candidate_boundary_mismatch'
    item = overlaps[0]
    if item.part_of_speech[0] != source.part_of_speech[0]:
        return None, 'candidate_pos_mismatch'
    if item.reading != source.reading:
        return None, 'candidate_context_reading_mismatch'
    ids = tokenizer.encode(candidate, add_special_tokens=False)
    return {'text': candidate, 'source': 'single_cjk_substitution_from_tokenizer_vocabulary',
            'dictionary_evidence': lexical_evidence,
            'source_context': {'surface': source.surface, 'reading': source.reading,
                               'pos': list(source.part_of_speech), 'start': source.start, 'end': source.end},
            'candidate_context': {'surface': item.surface, 'reading': item.reading,
                                  'pos': list(item.part_of_speech), 'start': item.start, 'end': item.end,
                                  'dictionary_form': item.dictionary_form},
            'model_tokens': tokenizer.convert_ids_to_tokens(ids),
            'contains_unknown_token': tokenizer.unk_token_id in ids,
            'audio_evidence': 'unavailable', 'semantic_evidence': 'not_checked',
            'review_required': True, 'automatic_replacement_allowed': False}, None


def analyze(source, tokenizer):
    from sudachipy import dictionary  # optional dependency, needed only to run the experiment
    analyzer = SudachiReadingAnalyzer()
    chars = vocabulary_characters(tokenizer)
    cache = {}
    rows = []
    counts = Counter()
    lexicon = dictionary.Dictionary()
    try:
        for segment in source['context']['document']['segments']:
            for index, sentence in enumerate(segment['sentences']):
                text = sentence['text']
                for morph in analyzer.analyze(text):
                    if morph.part_of_speech[0] != '形状詞' or len(morph.surface) < 2:
                        continue
                    counts['shape_morpheme_occurrences'] += 1
                    key = (morph.surface, morph.reading)
                    if key not in cache:
                        cache[key] = lexical_candidates(morph.surface, morph.reading, chars, lexicon)
                        counts['dictionary_lookups'] += cache[key][1]
                    raw, _ = cache[key]
                    candidate_rows, rejected = [], Counter()
                    for candidate, evidence in raw.items():
                        row, reason = contextualize(text, morph, candidate, evidence, analyzer, tokenizer)
                        if reason:
                            rejected[reason] += 1
                        else:
                            candidate_rows.append(row)
                    rows.append({'segment': segment['position'], 'sentence_index': index,
                                 'source_sentence': text, 'target_surface': morph.surface,
                                 'start_char': morph.start, 'end_char': morph.end,
                                 'reading': morph.reading, 'source_pos': list(morph.part_of_speech),
                                 'lexical_candidate_count': len(raw), 'candidates': candidate_rows,
                                 'context_rejections': dict(rejected)})
    finally:
        lexicon.close()
    counts['unique_surface_reading_pairs'] = len(cache)
    counts['unique_pairs_with_dictionary_candidates'] = sum(bool(v[0]) for v in cache.values())
    counts['occurrences_with_contextual_candidates'] = sum(bool(r['candidates']) for r in rows)
    counts['contextual_candidate_occurrences'] = sum(len(r['candidates']) for r in rows)
    return {'scope': 'Shadow-only one-CJK-character substitutions from tokenizer vocabulary, validated against exact dictionary form, reading, POS and sentence token boundary. No scoring or automatic replacement.',
            'coverage_limit': 'Only same-length changes replacing exactly one CJK unified ideograph with a single character present in the tokenizer vocabulary; no audio evidence; unknown and other constructions are not negative cases.',
            'vocabulary_cjk_characters': len(chars), 'sudachi_environment': sudachi_environment_identity(),
            'counts': dict(counts), 'cases': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input_artifact', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--model-id', default='tohoku-nlp/bert-base-japanese-v3')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists')
    data = args.input_artifact.read_bytes()
    source = json.loads(data)
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(args.model_id, local_files_only=True)
    result = analyze(source, tokenizer)
    result.update(input_artifact=str(args.input_artifact), input_sha256=hashlib.sha256(data).hexdigest(),
                  model_id=args.model_id, tokenizer_name=tokenizer.name_or_path,
                  tokenizer_commit=tokenizer.init_kwargs.get('_commit_hash'),
                  experiment_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write('\n')
    print(f"Wrote {args.output}: {result['counts']}")


if __name__ == '__main__':
    main()
