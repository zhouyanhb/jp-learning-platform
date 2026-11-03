"""Dictionary-supported compound coverage must stay shadow-only and bounded."""
from dataclasses import replace
from pathlib import Path

import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange
from jp_learning_platform.infrastructure.homophone_compound_candidates import compound_contextual_candidates
from jp_learning_platform.infrastructure.homophone_resolver import (
    BertMaskedLanguageHomophoneCandidateGenerator, HomophoneTarget, SudachiReadingAnalyzer,
)
from jp_learning_platform.infrastructure.homophone_shadow_audit import (
    expand_compound_noun_targets, run_shadow_audit,
)
from jp_learning_platform.homophone_shadow_batch import targets_from_audits
from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit


def setup_case(text, source='取り方', candidates=('採り', '撮り')):
    analyzer = SudachiReadingAnalyzer()
    start = text.index(source)
    morph = next(m for m in analyzer.analyze(text) if m.start == start and m.surface == source)
    target = HomophoneTarget(source, morph.reading, morph.part_of_speech, start, start + len(source))
    generator = BertMaskedLanguageHomophoneCandidateGenerator(analyzer=analyzer)
    generator._tokenizer = generator._model = generator._torch = object()
    generator._vocabulary_pieces = ()
    generator._inflected_candidates_by_suffix['り'] = tuple(analyzer.analyze_single_token(c) for c in candidates)
    return analyzer, generator, target


@pytest.mark.parametrize('text', ['蜂蜜の取り方', 'メモの取り方', '写真の取り方'])
def test_compound_generation_checks_components_but_does_not_decide_semantics(text):
    _, generator, target = setup_case(text)
    items, meta = compound_contextual_candidates(generator, text, target)
    candidate = next(x for x in items if x['text'] == '採り方')
    assert meta['status'] == 'completed'
    assert candidate['reading_evidence']['review_required'] is True
    assert candidate['reading_evidence']['audio_evidence'] == 'unavailable'
    assert ''.join(t['surface'] for t in candidate['morphology_evidence']['candidate_tokens']) == '採り方'
    assert 'accepted' not in candidate


def test_compound_candidate_crossing_target_boundary_is_rejected():
    text = '蜂蜜の取り方'
    analyzer, generator, target = setup_case(text, candidates=('採り',))
    class CrossBoundary:
        def analyze(self, sentence):
            tokens = analyzer.analyze(sentence)
            if '採り方' in sentence:
                return tuple(replace(m, end=m.end + 1) if m.surface == '方' else m for m in tokens)
            return tokens
        def analyze_single_token(self, word):
            return analyzer.analyze_single_token(word)
    generator.analyzer = CrossBoundary()
    items, meta = compound_contextual_candidates(generator, text, target)
    assert not items
    assert meta['filter_counts']['candidate_boundary_mismatch'] == 1


def test_opt_in_compound_target_preserves_existing_order_and_rejects_noncompound():
    text = '蜂蜜の取り方と席の番号'
    analyzer, _, target = setup_case(text)
    noun = next(m for m in analyzer.analyze(text) if m.surface == '番号')
    original = HomophoneCandidateGenerationAudit(0, 0, '取り方', target.reading, target.part_of_speech,
                                                  target.start, target.end, 'no_same_reading_lexical_candidate')
    unrelated = HomophoneCandidateGenerationAudit(0, 0, noun.surface, noun.reading, noun.part_of_speech,
                                                    noun.start, noun.end, 'no_same_reading_lexical_candidate')
    prior = HomophoneCandidateGenerationAudit(0, 0, '席', 'せき', ('名詞',), text.index('席'), text.index('席') + 1,
                                               'inflected_candidate_not_generated')
    sentence = Sentence(text, TimeRange(0, 2), ())
    seg = Segment(0, text, sentence.time_range, (sentence,))
    audits, stats = expand_compound_noun_targets((seg,), (original, unrelated, prior), analyzer)
    assert stats['added'] == 1 and stats['no_supported_compound_decomposition'] == 1
    assert audits[-1].reason == 'compound_noun_shadow_target'
    keys = list(targets_from_audits((seg,), audits))
    assert keys[0][3] == '席' and keys[-1][3] == '取り方'


def test_compound_scoring_never_mistakes_tokenization_for_dependency_rejection(monkeypatch):
    text = '蜂蜜の取り方'
    analyzer, generator, target = setup_case(text, candidates=('採り',))
    monkeypatch.setattr(BertMaskedLanguageHomophoneCandidateGenerator, 'score_for', lambda *args: .2)
    class Verifier:
        def verify(self, *args):
            pytest.fail('compound dependency anchors are not yet comparable')
    source_audit = HomophoneCandidateGenerationAudit(0, 0, target.text, target.reading, target.part_of_speech,
                                                      target.start, target.end, 'no_same_reading_lexical_candidate')
    sentence = Sentence(text, TimeRange(0, 2), ())
    seg = Segment(0, text, sentence.time_range, (sentence,))
    audits, _ = expand_compound_noun_targets((seg,), (source_audit,), analyzer)
    result = run_shadow_audit((seg,), audits, model_id='fake', device='cpu', top_k=3, limit=1,
                              positions=(0,), candidate_limit=3, model_call_limit=10, generator=generator,
                              verifier=Verifier(), score_unconfirmed_readings=True,
                              resolved_segments=(seg,), decisions=())
    row = result['targets'][0]
    assert row['source_audit_reasons'] == ['no_same_reading_lexical_candidate']
    item = next(c for c in row['candidates'] if c['text'] == '採り方')
    assert item['score_status'] == 'scored'
    assert item['dependency_status'] == 'not_checked'
    assert item['dependency_reason'] == 'compound_dependency_alignment_unavailable'
    assert item['automatic_replacement_allowed'] is False
    assert seg.text == text


def test_compound_review_distinguishes_unselected_from_generated_not_checked(tmp_path, monkeypatch):
    from jp_learning_platform.homophone_review_evaluation import evaluate_review_rows
    text = '蜂蜜の取り方'
    analyzer, generator, target = setup_case(text, candidates=('採り',))
    monkeypatch.setattr(BertMaskedLanguageHomophoneCandidateGenerator, 'score_for', lambda *args: .2)
    source_audit = HomophoneCandidateGenerationAudit(0, 0, target.text, target.reading, target.part_of_speech,
                                                      target.start, target.end, 'no_same_reading_lexical_candidate')
    sentence = Sentence(text, TimeRange(0, 2), ())
    seg = Segment(0, text, sentence.time_range, (sentence,))
    audits, _ = expand_compound_noun_targets((seg,), (source_audit,), analyzer)
    report = run_shadow_audit((seg,), audits, model_id='fake', device='cpu', top_k=3, limit=1,
                              positions=(0,), candidate_limit=3, model_call_limit=10, generator=generator,
                              score_unconfirmed_readings=True, resolved_segments=(seg,), decisions=())
    source = {'context': {'document': {'segments': [{'position': 0, 'sentences': [{'text': text}]}]}}}
    (tmp_path / 'ref.md').write_text('蜂蜜の採り方\n', encoding='utf-8')
    review_row = {'id': 'case', 'segment': '0', 'sentence_index': '0', 'start_char': str(target.start),
                  'source_sentence': text, 'target_surface': target.text, 'candidate': '採り方',
                  'reference_source': 'ref.md', 'reference_line': '1', 'reference_text': '蜂蜜の採り方',
                  'assistant_reference_label': '应替换', 'human_label': ''}
    unselected = evaluate_review_rows([review_row], {'cases': []}, source, root=tmp_path)['rows'][0]
    assert unselected['coverage'] == 'target_not_audited'
    shadow = {'cases': [{'id': 'case', 'source_sentence': text, 'audit': report['targets'][0]}]}
    selected = evaluate_review_rows([review_row], shadow, source, root=tmp_path)['rows'][0]
    assert selected['coverage'] == 'scored' and selected['dependency_status'] == 'not_checked'
    assert selected['outcome'] == 'unassessable' and selected['reading_state'] == 'review_required'


@pytest.mark.parametrize(('text', 'word'), [
    ('男の人は何がきっかけでこの商品が話題になったと言っていますか', 'きっかけ'),
    ('毎日のこんだてや調理法を講師が紹介します', 'こんだて'),
    ('私はやっぱり毎日のこんだてかな', 'こんだて'),
])
def test_dictionary_substrings_do_not_prove_a_compound(text, word, monkeypatch):
    analyzer, generator, target = setup_case(text, source=word, candidates=())
    def forbidden(*args):
        pytest.fail('uncertain decomposition must not generate candidates')
    monkeypatch.setattr(BertMaskedLanguageHomophoneCandidateGenerator, 'inflected_lexical_candidates_for', forbidden)
    items, evidence = compound_contextual_candidates(generator, text, target)
    assert items == ()
    assert evidence['status'] == 'compound_decomposition_needs_review'
    assert evidence['context_whole_morpheme_matches'] is True
    assert evidence['decomposition_evidence']['hypotheses']
    assert 'written_stem_not_reconstructable' in evidence['decomposition_evidence']['reasons']
    assert evidence['decomposition_evidence']['context_semantic_evidence'] == 'unavailable'


def test_compound_needs_review_is_not_counted_as_missing_candidate():
    from jp_learning_platform.homophone_review_evaluation import _classify_candidate
    audit = {'candidate_generation': {'status': 'compound_decomposition_needs_review'}, 'candidates': []}
    assert _classify_candidate(audit, '候補') == ('decomposition_needs_review', 'not_checked', None)


def test_productive_kana_hypothesis_is_uncertain_not_declared_invalid():
    from sudachipy import dictionary
    from jp_learning_platform.infrastructure.homophone_compound_candidates import assess_compound_decompositions
    lexicon = dictionary.Dictionary()
    try:
        hypotheses, evidence = assess_compound_decompositions('とり方', 'とりかた', lexicon)
    finally:
        lexicon.close()
    assert hypotheses
    assert evidence['status'] == 'needs_review'
