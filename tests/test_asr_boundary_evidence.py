"""ASR boundaries are weak evidence and never introduce unsafe cuts."""
from dataclasses import replace

from jp_learning_platform.domain import LearningWord, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import word_subtitle_builder as builder_module
from jp_learning_platform.infrastructure import japanese_display_syntax as syntax_module
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder, _asr_boundary_offsets


class EmptyAnalyzer:
    def analyze(self, text):
        return ()


class EmptySyntax:
    def analyze_dependencies(self, text):
        return ()


def sentence_with_edges(indexes=(1, 2)):
    words = tuple(Word('あ' * 10, TimeRange(i, i + 1)) for i in range(6))
    units = tuple(LearningWord('あ' * 20, i * 20, (i + 1) * 20,
                               (2 * i, 2 * i + 1), TimeRange(2 * i, 2 * i + 2))
                  for i in range(3))
    return Sentence('あ' * 60, TimeRange(0, 6), words=words,
                    learning_words=units, asr_boundary_word_indexes=indexes)


def test_offsets_require_complete_matching_words_and_preserve_raw_whitespace():
    words = (Word('資料を', TimeRange(0, 1)), Word('見て、', TimeRange(1, 2)), Word('ください', TimeRange(2, 3)))
    sentence = Sentence('資料を 見て、ください', TimeRange(0, 3), words=words, asr_boundary_word_indexes=(1, 2))
    assert _asr_boundary_offsets(sentence) == frozenset({4, 7})
    assert not _asr_boundary_offsets(replace(sentence, text='資料を 見て、くださいね'))


def test_bonus_requires_dependency_support_and_respects_learning_word_edges(monkeypatch):
    sentence = sentence_with_edges()
    monkeypatch.setattr(builder_module, '_independent_conjunction_spans', lambda text: ())
    monkeypatch.setattr(builder_module, '_short_main_clause_plan', lambda *args: None)
    monkeypatch.setattr(syntax_module, 'dependency_boundary_score', lambda tokens, offset: 6. if offset in (10, 20) else -4.)
    observed = {}
    original = builder_module._select_display_plan
    def capture(boundaries, priorities, safe, *args):
        observed.update(boundaries=boundaries, priorities=priorities, safe=safe)
        return original(boundaries, priorities, safe, *args)
    monkeypatch.setattr(builder_module, '_select_display_plan', capture)
    result = WordSubtitleBuilder(analyzer=EmptyAnalyzer(), syntax_analyzer=EmptySyntax())._display_cues(sentence)
    assert ''.join(item[0] for item in result) == sentence.text
    index = next(i for i, (offset, _) in enumerate(observed['boundaries']) if offset == 20)
    assert observed['priorities'][index] == 6.5
    assert 10 not in [offset for offset, _ in observed['boundaries']]
    assert all(item[3] != 10 for item in result)


def test_unsupported_asr_edge_gets_no_bonus(monkeypatch):
    sentence = sentence_with_edges((2,))
    monkeypatch.setattr(builder_module, '_independent_conjunction_spans', lambda text: ())
    monkeypatch.setattr(builder_module, '_short_main_clause_plan', lambda *args: None)
    monkeypatch.setattr(syntax_module, 'dependency_boundary_score', lambda tokens, offset: 0.)
    observed = {}
    original = builder_module._select_display_plan
    def capture(boundaries, priorities, safe, *args):
        observed.update(boundaries=boundaries, priorities=priorities)
        return original(boundaries, priorities, safe, *args)
    monkeypatch.setattr(builder_module, '_select_display_plan', capture)
    WordSubtitleBuilder(analyzer=EmptyAnalyzer(), syntax_analyzer=EmptySyntax())._display_cues(sentence)
    index = next(i for i, (offset, _) in enumerate(observed['boundaries']) if offset == 20)
    assert observed['priorities'][index] == 0.


def test_supported_asr_edge_can_break_an_otherwise_balanced_tie(monkeypatch):
    monkeypatch.setattr(builder_module, '_independent_conjunction_spans', lambda text: ())
    monkeypatch.setattr(builder_module, '_short_main_clause_plan', lambda *args: None)
    monkeypatch.setattr(syntax_module, 'dependency_boundary_score', lambda tokens, offset: 6. if offset in (20, 40) else 0.)
    builder = WordSubtitleBuilder(analyzer=EmptyAnalyzer(), syntax_analyzer=EmptySyntax())
    plain = builder._display_cues(sentence_with_edges(()))
    marked = builder._display_cues(sentence_with_edges((4,)))
    assert [part[3] for part in plain] == [20, 60]
    assert [part[3] for part in marked] == [40, 60]


def test_offset_mapping_implementation_participates_in_builder_identity(monkeypatch):
    builder = WordSubtitleBuilder(analyzer=EmptyAnalyzer(), syntax_analyzer=EmptySyntax())
    before = builder.cache_fingerprint_identity()
    getsource = builder_module.inspect.getsource
    def changed_source(fn):
        source = getsource(fn)
        return source + '\n# changed mapping' if fn is builder_module._asr_boundary_offsets else source
    monkeypatch.setattr(builder_module.inspect, 'getsource', changed_source)
    assert builder.cache_fingerprint_identity() != before
