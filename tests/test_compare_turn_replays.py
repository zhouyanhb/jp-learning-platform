from experiments.compare_turn_replays import boundaries, reference_relation


def test_boundary_offsets_and_reference_labels_are_conservative():
    reference = '男：最初の話をここで続けます。次も同じ人が話します。\n女：別の人が続いて話をします。'
    before = '最初の話をここで続けます次も同じ人が話します'
    after = '別の人が続いて話をします'
    relation, lines = reference_relation(before + after, len(before), reference)
    assert relation == 'different_speakers_candidate' and lines == '1|2'
    pos = len('最初の話をここで続けます')
    relation, _ = reference_relation(before, pos, reference)
    assert relation == 'same_speaker_candidate'
    relation, _ = reference_relation('未確認の短文', 2, reference)
    assert relation == 'unknown'


def test_boundary_comparison_excludes_final_endpoint():
    text, points = boundaries([{'text': 'あ、い', 'start_seconds': 0, 'end_seconds': 1},
                               {'text': 'う。', 'start_seconds': 1, 'end_seconds': 2}])
    assert text == 'あいう' and points == {2: (0, 1)}
