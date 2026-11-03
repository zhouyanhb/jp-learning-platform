from types import SimpleNamespace

import pytest

from experiments.homophone_scoring_diagnostics import contexts_for, score_pll, shared_fragments
from jp_learning_platform.infrastructure.homophone_resolver import HomophoneTarget


def test_pll_masks_each_target_token_and_sums_log_probabilities():
    torch = pytest.importorskip('torch')
    class Tokenizer:
        unk_token_id = 99
        mask_token_id = 9
        def encode(self, text, add_special_tokens=False):
            return {'a': [1], 'bc': [2, 3], 'd': [4], 'abcd': [1, 2, 3, 4]}[text]
        def convert_ids_to_tokens(self, ids):
            return [str(i) for i in ids]
        def build_inputs_with_special_tokens(self, ids):
            return [7, *ids, 8]
    class Model:
        config = SimpleNamespace(max_position_embeddings=20)
        def __call__(self, input_ids, attention_mask):
            assert input_ids.tolist() == [[7, 1, 9, 3, 4, 8], [7, 1, 2, 9, 4, 8]]
            return SimpleNamespace(logits=torch.zeros((2, 6, 10)))
    result = score_pll(Tokenizer(), Model(), torch, 'abcd', HomophoneTarget('bc', '', (), 1, 3), 'bc')
    assert result['status'] == 'scored'
    assert result['token_count'] == 2
    assert result['sum_log_probability'] == pytest.approx(2 * result['mean_log_probability'])
    assert result['mean_log_probability'] == pytest.approx(-2.302585, abs=1e-5)


def test_pll_does_not_guess_when_full_sentence_tokenization_differs():
    class Tokenizer:
        unk_token_id = 99
        def encode(self, text, add_special_tokens=False):
            return {'a': [1], 'bc': [2, 3], 'd': [4], 'abcd': [5]}[text]
        def convert_ids_to_tokens(self, ids):
            return [str(i) for i in ids]
    result = score_pll(Tokenizer(), None, None, 'abcd', HomophoneTarget('bc', '', (), 1, 3), 'bc')
    assert result['status'] == 'token_boundary_mismatch'
    assert result['sum_log_probability'] is None


def test_controls_are_reproducible_diverse_and_exclude_exact_targets():
    case = {'segment': 128, 'start_char': 5, 'id': 'test', 'target_surface': '取り方', 'candidate': '採り方'}
    segments = {position: {'sentences': [{'text': f'無関係の文{position}'}]} for position in range(257)}
    contexts = contexts_for(case, segments)
    assert contexts == contexts_for(case, segments)
    controls = [c for c in contexts if c['name'].startswith('control_')]
    assert len(controls) == len({c['topic'] for c in controls}) == 5
    assert all(abs(c['segment'] - case['segment']) >= 22 for c in controls)
    assert shared_fragments('蜂蜜が取りやすい', '取り方') == ['取り']
