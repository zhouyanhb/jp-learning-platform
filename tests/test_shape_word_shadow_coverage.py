from types import SimpleNamespace

from experiments.shape_word_shadow_coverage import contextualize, lexical_candidates, vocabulary_characters


class Entry:
    def __init__(self, surface, reading, pos='形状詞'):
        self._surface, self._reading, self._pos = surface, reading, pos
    def surface(self): return self._surface
    def reading_form(self): return self._reading
    def dictionary_form(self): return self._surface
    def part_of_speech(self): return (self._pos, '一般', '*', '*', '*', '*')


class Lexicon:
    def lookup(self, word):
        return {'暖か': [Entry('暖か', 'アタタカ')],
                '冷か': [Entry('冷か', 'ツメタカ')],
                '爽か': [Entry('爽か', 'アタタカ', '名詞')]}.get(word, [])


class Tokenizer:
    unk_token_id = 99
    def get_vocab(self): return {'暖': 1, '##冷': 2, '爽': 3, '##か': 4, '[UNK]': 99}
    def encode(self, text, add_special_tokens=False): return [1, 4]
    def convert_ids_to_tokens(self, ids): return ['暖', '##か']


def test_substitution_uses_dictionary_pos_and_whole_word_reading():
    chars = vocabulary_characters(Tokenizer())
    result, tested = lexical_candidates('温か', 'あたたか', chars, Lexicon())
    assert tested == 3
    assert list(result) == ['暖か']
    assert result['暖か']['dictionary_readings'] == ['あたたか']


def test_context_requires_exact_boundary_pos_and_reading_and_stays_review_only():
    pos = ('形状詞', '一般', '*', '*', '*', '*')
    source = SimpleNamespace(surface='温か', reading='あたたか', part_of_speech=pos, start=1, end=3)
    item = SimpleNamespace(surface='暖か', reading='あたたか', part_of_speech=pos, start=1, end=3, dictionary_form='暖か')
    class Analyzer:
        def analyze(self, text):
            assert text == '絵暖かな'
            return [item]
    result, reason = contextualize('絵温かな', source, '暖か', {}, Analyzer(), Tokenizer())
    assert reason is None and result['review_required'] is True
    assert result['automatic_replacement_allowed'] is False
    assert result['audio_evidence'] == 'unavailable'
    item.end = 4
    result, reason = contextualize('絵温かな', source, '暖か', {}, Analyzer(), Tokenizer())
    assert result is None and reason == 'candidate_boundary_mismatch'
