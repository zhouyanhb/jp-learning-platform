"""Conservative predicate-plus-nominal-suffix shadow candidates.

This module only generates auditable candidates; it cannot authorize a change.
"""
from collections import Counter

from jp_learning_platform.infrastructure.homophone_resolver import (
    HomophoneTarget, _compatible_part_of_speech, _compatible_script_change,
    _normalize_reading, _trailing_hiragana, _inflected_surface_from_lemma,
)


def compound_decompositions(surface, reading, lexicon):
    """Dictionary-supported verb/adjective stem + nominal suffix splits."""
    found = []
    for split in range(1, len(surface)):
        left, right = surface[:split], surface[split:]
        predicates = [x for x in lexicon.lookup(left)
                      if x.surface() == left and x.part_of_speech()[0] in {'動詞', '形容詞'}
                      and str(x.part_of_speech()[5]).startswith('連用形')]
        suffixes = [x for x in lexicon.lookup(right)
                    if x.surface() == right and x.part_of_speech()[0:2] == ('接尾辞', '名詞的')]
        for predicate in predicates:
            for suffix in suffixes:
                first = _normalize_reading(predicate.reading_form())
                second = _normalize_reading(suffix.reading_form())
                if first and second and first + second == reading:
                    info = (left, right, first, second, tuple(predicate.part_of_speech()),
                            str(predicate.dictionary_form()))
                    if info not in found:
                        found.append(info)
    return tuple(found)


def assess_compound_decompositions(surface, reading, lexicon):
    """Assess generation evidence; an unresolved split is not a negative verdict.

    The existing inflection generator requires a reconstructable written stem.
    Individual dictionary entries and matching readings alone do not establish
    that a whole word is composed from those entries.
    """
    decompositions = compound_decompositions(surface, reading, lexicon)
    unique = {(item[0], item[1], item[5]) for item in decompositions}
    whole = sorted({str(entry.dictionary_form()) for entry in lexicon.lookup(surface)
                    if entry.surface() == surface and entry.part_of_speech()[0] == '名詞'
                    and _normalize_reading(entry.reading_form()) == reading})
    hypotheses = []
    for left, right, first, second, pos, lemma in decompositions:
        reconstructable = _inflected_surface_from_lemma(left, lemma, lemma) == left
        hypotheses.append({'stem': left, 'suffix': right, 'stem_lemma': lemma,
                           'stem_reading': first, 'suffix_reading': second,
                           'stem_pos': list(pos), 'written_stem_reconstructable': reconstructable})
    reasons = []
    if len(unique) > 1:
        reasons.append('multiple_decomposition_hypotheses')
    if decompositions and not all(h['written_stem_reconstructable'] for h in hypotheses):
        reasons.append('written_stem_not_reconstructable')
    status = ('unavailable' if not decompositions else
              'needs_review' if reasons else 'eligible_for_shadow_generation')
    return decompositions, {'status': status, 'reasons': reasons, 'hypotheses': hypotheses,
        'whole_word_dictionary_noun_forms': whole,
        'whole_word_dictionary_match_is_not_decomposition_proof': True,
        'context_semantic_evidence': 'unavailable', 'audio_evidence': 'unavailable'}


def compound_contextual_candidates(generator, text, target):
    """Generate sourced, boundary-checked compound candidates for shadow audit."""
    from sudachipy import dictionary
    analyzer = generator.analyzer
    if analyzer is None or text[target.start:target.end] != target.text:
        return (), {'status': 'source_mismatch'}
    source = [m for m in analyzer.analyze(text) if m.start == target.start
              and m.end == target.end and m.surface == target.text]
    if len(source) != 1:
        return (), {'status': 'target_boundary_mismatch'}
    source = source[0]
    if source.part_of_speech[0] != '名詞' or not _compatible_part_of_speech(target.part_of_speech, source.part_of_speech):
        return (), {'status': 'target_pos_mismatch'}
    if target.reading != source.reading:
        return (), {'status': 'target_reading_mismatch'}
    lexicon = dictionary.Dictionary()
    counts = Counter()
    examples = {}
    try:
        decompositions, decomposition_evidence = assess_compound_decompositions(target.text, target.reading, lexicon)
        if not decompositions:
            return (), {'status': 'compound_decomposition_unavailable', 'decomposition_evidence': decomposition_evidence}
        if decomposition_evidence['status'] == 'needs_review':
            return (), {'status': 'compound_decomposition_needs_review',
                        'decomposition_evidence': decomposition_evidence,
                        'context_whole_morpheme_matches': True}
        found = {}
        for left, right, left_reading, right_reading, left_pos, lemma in decompositions:
            stem_target = HomophoneTarget(left, left_reading, left_pos, target.start, target.start + len(left))
            old = generator.inflected_lexical_candidates_for(stem_target)
            pool = generator._inflected_candidates_by_suffix.get(_trailing_hiragana(left), ())
            surfaces = dict.fromkeys([*(m.surface for m in pool), *old])
            for replacement in surfaces:
                candidate_text = replacement + right
                if candidate_text == target.text or not _compatible_script_change(target.text, candidate_text):
                    continue
                counts['constructed'] += 1
                # A candidate stem must have a dictionary verb/adjective reading
                # and conjugation compatible with the source stem.
                entries = [e for e in lexicon.lookup(replacement)
                           if e.surface() == replacement and _compatible_part_of_speech(left_pos, tuple(e.part_of_speech()))
                           and tuple(e.part_of_speech())[4:6] == left_pos[4:6]
                           and _normalize_reading(e.reading_form()) == left_reading]
                if not entries:
                    counts['stem_morphology_or_reading_mismatch'] += 1
                    continue
                changed = text[:target.start] + candidate_text + text[target.end:]
                end = target.start + len(candidate_text)
                tokens = [m for m in analyzer.analyze(changed) if m.start < end and m.end > target.start]
                if (not tokens or tokens[0].start != target.start or tokens[-1].end != end
                    or any(a.end != b.start for a, b in zip(tokens, tokens[1:]))
                    or ''.join(m.surface for m in tokens) != candidate_text):
                    counts['candidate_boundary_mismatch'] += 1
                    examples.setdefault('candidate_boundary_mismatch', [])
                    if len(examples['candidate_boundary_mismatch']) < 5:
                        examples['candidate_boundary_mismatch'].append(candidate_text)
                    continue
                if ''.join(m.reading for m in tokens) != target.reading:
                    counts['contextual_reading_mismatch'] += 1
                    continue
                if len(tokens) == 1:
                    if not _compatible_part_of_speech(source.part_of_speech, tokens[0].part_of_speech):
                        counts['candidate_pos_mismatch'] += 1
                        continue
                elif (len(tokens) != 2 or tokens[0].surface != replacement or tokens[0].end != target.start + len(replacement)
                      or not _compatible_part_of_speech(left_pos, tokens[0].part_of_speech)
                      or tokens[0].part_of_speech[4:6] != left_pos[4:6]
                      or tokens[1].surface != right or tokens[1].part_of_speech[0:2] != ('接尾辞', '名詞的')):
                    counts['component_boundary_or_pos_mismatch'] += 1
                    continue
                # Even when single-token, the candidate is a generated compound;
                # surface/reading agreement alone is not semantic evidence.
                found.setdefault(candidate_text, {'text': candidate_text,
                    'reading_evidence': {'source_context_reading': target.reading,
                        'candidate_context_reading': ''.join(m.reading for m in tokens),
                        'shared_readings': [target.reading], 'source': 'sudachi_dictionary_and_context',
                        'audio_evidence': 'unavailable', 'status': 'compound_candidate_unconfirmed',
                        'review_required': True},
                    'morphology_evidence': {'status': 'compound_boundaries_and_components_match',
                        'source_lemma': source.dictionary_form, 'source_stem': left,
                        'source_stem_lemma': lemma, 'candidate_stem': replacement,
                        'candidate_stem_lemmas': sorted({str(e.dictionary_form()) for e in entries}),
                        'suffix': right, 'suffix_reading': right_reading,
                        'candidate_tokens': [{'surface': m.surface, 'start': m.start, 'end': m.end,
                                              'reading': m.reading, 'pos': list(m.part_of_speech)} for m in tokens]}})
                counts['eligible'] += 1
        return tuple(found.values()), {'status': 'completed', 'generation_scope': 'dictionary_predicate_nominal_suffix_vocabulary_stems',
            'decomposition_evidence': decomposition_evidence, 'context_whole_morpheme_matches': True,
            'decomposition_count': len(decompositions), 'filter_counts': dict(counts), 'filtered_examples': examples,
            'source_lemma': source.dictionary_form, 'source_readings': [source.reading],
            'reading_source': 'sudachi_dictionary_and_context',
            'coverage_limitation': 'only vocabulary-stem substitutions with dictionary-supported suffix decomposition'}
    finally:
        lexicon.close()
