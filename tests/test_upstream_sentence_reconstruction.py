"""Semantic reconstruction must preserve speech and previously repaired cuts."""
import json
from pathlib import Path
import unicodedata

import pytest
from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest

ROOT = Path(__file__).parents[1]
CASES = json.loads((ROOT / 'data/language_sentence_boundaries/upstream_reconstruction_regressions.json').read_text())['cases']
DISPLAY = json.loads((ROOT / 'data/display_subtitle_blocks/semantic_boundary_regressions.json').read_text())['cases']


def compact(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if c.isalnum())


def resolve(sentences):
    segments = tuple(Segment(i, s.text, s.time_range, (s,)) for i, s in enumerate(sentences))
    return JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
        SentenceBoundaryResolutionRequest(Path('test.mp3'), Path('work'), 'test', segments))


@pytest.mark.parametrize('case', CASES, ids=lambda c: str(c['baseline_sentence_numbers']))
def test_recorded_upstream_boundaries_preserve_words_and_question_scope(case):
    before = tuple(_sentence_from_payload(s) for s in case['sentences'])
    result = resolve(before)
    after = tuple(s for seg in result.segments for s in seg.sentences)
    assert [compact(s.text) for s in after] == [compact(t) for t in case['expected_sentences']]
    assert [s.is_question for s in after] == case['expected_question_flags']
    assert tuple(w for s in before for w in s.words) == tuple(w for s in after for w in s.words)
    # Restarting from saved sentence output must keep the reconstructed boundary.
    again = tuple(s for seg in resolve(after).segments for s in seg.sentences)
    assert [compact(s.text) for s in again] == [compact(s.text) for s in after]


@pytest.mark.parametrize('case', DISPLAY, ids=lambda c: str(c['baseline_cue_index']))
def test_reconstruction_does_not_reintroduce_protected_display_boundary(case):
    words = tuple(Word(u['text'], TimeRange(u['start'], u['end'])) for u in case['units'])
    source = Sentence(''.join(w.text for w in words), TimeRange(0, case['duration']), words=words)
    rebuilt = resolve((source,))
    parts = [text for seg in rebuilt.segments for s in seg.sentences
             for text, _ in WordSubtitleBuilder()._display_parts(s)]
    assert compact(''.join(parts)) == compact(case['sentence_text'])
    offsets = []; cursor = 0
    for text in parts[:-1]:
        cursor += len(compact(text)); offsets.append(cursor)
    old_text = ''.join(case['sentence_text'].split())
    forbidden = len(compact(old_text[:case['forbidden_compact_offset']]))
    assert forbidden not in offsets


@pytest.mark.parametrize('text', [
    '紙を取ってそれで箱を作る',
    '探している人もいるけど私は考えてない',
    '経費がかかるからこの際やめてもいいと思います',
    '自信が持てないですから説明してください',
    'よかったんですけど次は別の方法で試します',
    '「自信が持てなくてだから辞めた」と言った',
])
def test_dependent_connectives_auxiliaries_and_quotes_stay_attached(text):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _split_discourse_restarts
    words = tuple(Word(c, TimeRange(i*.1, (i+1)*.1)) for i,c in enumerate(text))
    source = Sentence(text, TimeRange(0, len(text)*.1), words=words)
    result, _ = _split_discourse_restarts((Segment(0,text,source.time_range,(source,)),), SudachiMorphologicalAnalyzer())
    assert [s.text for s in result[0].sentences] == [text]
