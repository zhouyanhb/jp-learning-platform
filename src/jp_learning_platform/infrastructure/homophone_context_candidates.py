"""Conservative contextual candidate evidence for independent shadow auditing."""
from collections import Counter

from jp_learning_platform.infrastructure.homophone_resolver import (
    _compatible_part_of_speech, _compatible_script_change, _normalize_reading,
    _trailing_hiragana,
)


def contextual_candidates(generator, text, target):
    """Return contextual same-reading candidates; never authorize replacements.

    Dictionary readings are lexical possibilities, not acoustic observations.
    This intentionally runs only in the independent audit path.
    """
    analyzer = generator.analyzer
    if analyzer is None or text[target.start:target.end] != target.text:
        return (), {'status': 'source_mismatch'}
    matches = [m for m in analyzer.analyze(text)
               if m.start == target.start and m.end == target.end and m.surface == target.text]
    if len(matches) != 1:
        return (), {'status': 'target_boundary_mismatch'}
    source = matches[0]
    if not _compatible_part_of_speech(target.part_of_speech, source.part_of_speech):
        return (), {'status': 'target_pos_mismatch'}
    if target.reading != source.reading:
        return (), {'status': 'target_reading_mismatch'}

    from sudachipy import dictionary
    lexicon = dictionary.Dictionary()
    counts = Counter()
    filtered_examples = {}
    try:
        def reject(reason, surface):
            counts[reason] += 1
            examples = filtered_examples.setdefault(reason, [])
            if len(examples) < 5:
                examples.append(surface)

        def lexical_readings(surface, morphology):
            result = set()
            for entry in lexicon.lookup(surface):
                pos = tuple(entry.part_of_speech())
                if (entry.surface() == surface
                    and _compatible_part_of_speech(morphology.part_of_speech, pos)
                    and len(pos) > 5 and len(morphology.part_of_speech) > 5
                    and pos[4:6] == morphology.part_of_speech[4:6]):
                    reading = _normalize_reading(entry.reading_form())
                    if reading:
                        result.add(reading)
            return result

        source_dictionary_readings = lexical_readings(target.text, source)
        source_readings = set(source_dictionary_readings)
        source_readings.add(source.reading)
        # Populate the same bounded vocabulary-based stem pool used by the existing
        # generator.  Its final POS filter must not erase the pre-filter pool.
        old = generator.inflected_lexical_candidates_for(target)
        pool = generator._inflected_candidates_by_suffix.get(_trailing_hiragana(target.text), ())
        surfaces = dict.fromkeys([*(item.surface for item in pool), *old])
        found = []
        for surface in surfaces:
            if surface == target.text or not _compatible_script_change(target.text, surface):
                continue
            counts['constructed'] += 1
            # Lexicon readings provide a cheap, sourced prefilter before sentence
            # reanalysis. Keep all possible readings here, then check morphology.
            entries = lexicon.lookup(surface)
            possible = {_normalize_reading(entry.reading_form()) for entry in entries}
            if not source_readings.intersection(possible):
                reject('reading_mismatch', surface)
                continue
            replaced = text[:target.start] + surface + text[target.end:]
            end = target.start + len(surface)
            candidates = [m for m in analyzer.analyze(replaced)
                          if m.start == target.start and m.end == end and m.surface == surface]
            if len(candidates) != 1:
                reject('candidate_boundary_mismatch', surface)
                continue
            candidate = candidates[0]
            if not _compatible_part_of_speech(source.part_of_speech, candidate.part_of_speech):
                reject('candidate_pos_mismatch', surface)
                continue
            if (len(source.part_of_speech) > 5 and len(candidate.part_of_speech) > 5
                and source.part_of_speech[5] != candidate.part_of_speech[5]):
                reject('candidate_inflection_mismatch', surface)
                continue
            candidate_dictionary_readings = lexical_readings(surface, candidate)
            candidate_readings = set(candidate_dictionary_readings)
            candidate_readings.add(candidate.reading)
            shared = sorted(source_readings & candidate_readings)
            if not shared:
                reject('contextual_reading_mismatch', surface)
                continue
            primary_match = source.reading == candidate.reading
            ambiguous_reading = len(source_readings) > 1
            found.append({'text': surface, 'reading_evidence': {
                'source_context_reading': source.reading,
                'candidate_context_reading': candidate.reading,
                'source_dictionary_readings': sorted(source_dictionary_readings),
                'candidate_dictionary_readings': sorted(candidate_dictionary_readings),
                'shared_readings': shared, 'source': 'sudachi_dictionary_and_context',
                'audio_evidence': 'unavailable',
                'status': ('dictionary_alternative_unconfirmed' if not primary_match else
                           'multiple_source_readings_unconfirmed' if ambiguous_reading else
                           'context_readings_match'),
                'review_required': not primary_match or ambiguous_reading,
            }, 'morphology_evidence': {'status': 'context_boundary_pos_inflection_match',
                'source_lemma': source.dictionary_form, 'candidate_lemma': candidate.dictionary_form}})
            counts['eligible'] += 1
        return tuple(found), {'status': 'completed', 'filter_counts': dict(counts),
                              'filtered_examples': filtered_examples,
                              'source_lemma': source.dictionary_form,
                              'source_readings': sorted(source_readings),
                              'reading_source': 'sudachi_dictionary_and_context'}
    finally:
        lexicon.close()
