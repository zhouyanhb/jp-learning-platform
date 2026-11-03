"""Context and reading evidence must not silently authorize corrections."""
from dataclasses import replace
from types import SimpleNamespace

import pytest

from jp_learning_platform.domain import Segment, Sentence, TimeRange
from jp_learning_platform.infrastructure.homophone_context_candidates import contextual_candidates
from jp_learning_platform.infrastructure.homophone_resolver import (
    BertMaskedLanguageHomophoneCandidateGenerator, HomophoneTarget, SudachiReadingAnalyzer,
)
from jp_learning_platform.infrastructure.homophone_shadow_audit import run_shadow_audit
from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit


def fixture(text, source, candidates):
    analyzer = SudachiReadingAnalyzer()
    pos = text.index(source)
    morph = next(m for m in analyzer.analyze(text) if m.start == pos and m.surface == source)
    target = HomophoneTarget(source, morph.reading, morph.part_of_speech, pos, pos + len(source))
    generator = BertMaskedLanguageHomophoneCandidateGenerator(analyzer=analyzer)
    generator._tokenizer = generator._model = generator._torch = object()
    generator._vocabulary_pieces = ()
    generator._inflected_candidates_by_suffix[source[-1:]] = tuple(
        analyzer.analyze_single_token(word) for word in candidates
    )
    return generator, target


def test_context_restores_verb_candidate_and_rejects_unrelated_reading():
    text = '授業が伸びたとかで遅れてくる'
    generator, target = fixture(text, '伸び', ['延び', '忍び'])
    assert generator.analyzer.analyze_single_token('延び').part_of_speech[0] == '名詞'
    items, audit = contextual_candidates(generator, text, target)
    assert [item['text'] for item in items] == ['延び']
    assert items[0]['morphology_evidence']['candidate_lemma'] == '延びる'
    assert audit['filter_counts']['reading_mismatch'] == 1


def test_dictionary_alternative_is_unconfirmed_even_in_context():
    text = '席が開くのを待っている'
    generator, target = fixture(text, '開く', ['空く', '引く'])
    items, audit = contextual_candidates(generator, text, target)
    candidate = next(item for item in items if item['text'] == '空く')
    assert candidate['reading_evidence']['shared_readings'] == ['あく']
    assert candidate['reading_evidence']['review_required']
    assert candidate['reading_evidence']['audio_evidence'] == 'unavailable'
    assert 'ひらく' in audit['source_readings']


def test_candidate_must_match_exact_context_boundary():
    text = '授業が伸びた'
    generator, target = fixture(text, '伸び', ['延び'])
    real = generator.analyzer
    class SplitCandidate:
        def analyze(self, sentence):
            tokens = real.analyze(sentence)
            if '延び' in sentence:
                return tuple(replace(m, end=m.end + 1) if m.surface == '延び' else m for m in tokens)
            return tokens
        def analyze_single_token(self, text):
            return real.analyze_single_token(text)
    generator.analyzer = SplitCandidate()
    items, audit = contextual_candidates(generator, text, target)
    assert not items
    assert audit['filter_counts']['candidate_boundary_mismatch'] == 1


def test_negative_context_is_only_a_candidate_not_a_decision():
    text = '問題用紙を開けてください'
    generator, target = fixture(text, '開け', ['空け'])
    items, _ = contextual_candidates(generator, text, target)
    assert [item['text'] for item in items] == ['空け']
    assert 'accepted' not in items[0]


@pytest.mark.parametrize(('text', 'source', 'candidate'), [
    ('蜂蜜が取りやすくなった。', '取り', '採り'),
    ('問題用紙にメモを取ってもかまいません。', '取っ', '採っ'),
    ('私は彼女の手を取りました。', '取り', '採り'),
])
def test_contextual_morphology_generates_candidates_without_deciding_meaning(text, source, candidate):
    generator, target = fixture(text, source, [candidate])
    items, meta = contextual_candidates(generator, text, target)
    item = next(item for item in items if item['text'] == candidate)
    assert meta['status'] == 'completed'
    assert item['morphology_evidence']['status'] == 'context_boundary_pos_inflection_match'
    # The same morphology can occur in a valid correction or an invalid one;
    # generation and dictionary reading are never a semantic acceptance.
    assert item['reading_evidence']['review_required'] is True
    assert 'accepted' not in item


def test_unconfirmed_alternate_does_not_reach_scoring_or_dependency(monkeypatch):
    text = '席が開くのを待っている'
    generator, target = fixture(text, '開く', ['空く'])
    score_calls = []
    def score(self, sentence, t, candidate):
        score_calls.append(candidate)
        return .5
    monkeypatch.setattr(BertMaskedLanguageHomophoneCandidateGenerator, 'score_for', score)
    class Verifier:
        def verify(self, *args):
            pytest.fail('unconfirmed reading reached dependency verification')
    sentence = Sentence(text, TimeRange(0, 2), ())
    segment = Segment(0, text, sentence.time_range, (sentence,))
    audit = HomophoneCandidateGenerationAudit(0, 0, target.text, target.reading, target.part_of_speech,
                                             target.start, target.end, 'inflected_candidate_not_generated')
    result = run_shadow_audit((segment,), (audit,), model_id='fake', device='cpu', top_k=3,
                              limit=1, positions=(0,), candidate_limit=3, model_call_limit=10,
                              generator=generator, verifier=Verifier())
    candidate = result['targets'][0]['candidates'][0]
    assert candidate['score_status'] == 'reading_review_required'
    assert candidate['dependency_status'] == 'not_checked'
    assert candidate['review_required'] is True
    assert score_calls == []
