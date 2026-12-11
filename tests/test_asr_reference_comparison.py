from experiments.asr_reference_comparison import folded, match


def test_literal_matching_ignores_punctuation_but_does_not_equate_homophones():
    assert folded('１０代が、ターゲット！') == '10代がターゲット'
    assert match('10代がターゲットです', ['十代がターゲット', '10代がターゲット']) == '10代がターゲット'
    assert match('重大がターゲットです', ['十代がターゲット', '10代がターゲット']) is None


def test_alternative_words_are_not_automatically_judged_correct():
    assert match('前年のデータです', ['昨年のデータ']) is None
