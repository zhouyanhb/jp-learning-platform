import csv
import json
import re

import pytest

from jp_learning_platform.cross_speaker_merge_audit import (
    DEFAULT_SPEAKER_PATTERN, audit, main, split_speaker, units_from_artifact,
)

# Speaker labels follow the checked reference script: seg-222's two sentences are both 男１ (one
# speaker), the reply is 女, and seg-224 is a real change of speaker (男２ -> 男１).
REFERENCE = '\n'.join([
    '男１：ああ、お客様も積極的に席を空けてくれそうですね。',
    '男１：今のスタッフの人数では対応が難しそうですが……',
    '女：やっぱり席を増やすのが優先だと思います。',
    '女：今の広さのままでももう少し席を追加できるんじゃないでしょうか。',
    '男２：席と席の間が狭くなってしまいますよね。',
    '男１：うーん、そうですね。',
    '問題３　店の人は何をしますか。',
])


def unit(text, n=0):
    return {'id': f'cue-{n}', 'text': text, 'start_seconds': 2313.0, 'end_seconds': 2321.0}


def test_real_cross_speaker_pair_is_listed_with_both_lines():
    rows, summary = audit([unit('席と席の間が狭くなってしまいますよねうーんそうですね')], REFERENCE)
    assert len(rows) == 1
    row = rows[0]
    assert row['category'] == 'different_labelled_speakers'
    assert row['speakers'] == '男2 / 男1' and row['reference_lines'] == '5 | 6'
    assert all(int(x) >= 4 for x in row['exclusive_chars'].split(' | '))
    assert row['human_label'] == '' and summary['counts']['different_labelled_speakers'] == 1
    assert 'not an error total' in summary['note']


def test_turn_change_between_man_and_woman_is_listed():
    rows, _ = audit([unit('今のスタッフの人数では対応が難しそうですがやっぱり席を増やすのが優先だと思います')], REFERENCE)
    assert [(r['category'], r['speakers']) for r in rows] == [('different_labelled_speakers', '男1 / 女')]


def test_same_speaker_pair_in_the_checked_script_is_not_flagged():
    # seg-222: both sentences are 男１ in the reference script.
    rows, summary = audit([unit('お客様も積極的に席を空けてくれそうですね今のスタッフの人数では対応が難しそうですが')], REFERENCE)
    assert rows == []
    assert summary['counts']['multi_line_same_or_unlabelled'] == 1


def test_separate_turns_and_same_speaker_continuation_are_not_flagged():
    units = [unit('今のスタッフの人数では対応が難しそうですが', 0),
             unit('やっぱり席を増やすのが優先だと思います', 1),
             unit('やっぱり席を増やすのが優先だと思います今の広さのままでももう少し席を追加できるんじゃないでしょうか', 2)]
    rows, summary = audit(units, REFERENCE)
    assert rows == []
    assert summary['counts']['aligned'] == 3


def test_labelled_turn_joined_to_unlabelled_prompt_is_a_separate_category():
    rows, _ = audit([unit('うーんそうですね店の人は何をしますか')], REFERENCE)
    assert [r['category'] for r in rows] == ['labelled_vs_unlabelled']


def test_text_repeated_in_another_line_is_marked_uncertain_not_a_confirmed_merge():
    # The unit can be explained by lines 1+2 (different speakers) or entirely by line 3 (女):
    # the first two lines are only repeated wording, so a speaker change must not be asserted.
    reference = '\n'.join(['男１：資料を作るときは、', '男２：大きめの文字にするとか。',
                           '女：資料を作るときは大きめの文字にするとか。'])
    rows, summary = audit([unit('資料を作るときは大きめの文字にするとか')], reference)
    assert [r['category'] for r in rows] == ['alignment_uncertain_repeated_text']
    assert rows[0]['repeated_text_lines'] == '1 2'
    assert rows[0]['matched_spans'].startswith('L1:0-8')
    assert summary['counts']['alignment_uncertain_repeated_text'] == 1
    assert 'different_labelled_speakers' not in summary['counts']


def test_single_line_match_is_uncertain_when_another_speaker_says_same_text():
    rows, summary = audit([unit('そうですね')], '男１：そうですね。\n女：そうですね。')
    assert len(rows) == 1
    assert rows[0]['category'] == 'alignment_uncertain_repeated_text'
    assert rows[0]['reference_lines'] == '1 | 2'
    assert summary['counts']['alignment_uncertain_repeated_text'] == 1


def test_inline_reference_labels_keep_original_coordinates_and_report_merged_turn():
    from jp_learning_platform.cross_speaker_merge_audit import reference_lines
    reference = '大学で話しています。女：こんにちは、よろしくお願いします。男：はい、こちらこそお願いします。'
    parts = reference_lines(reference, re.compile(DEFAULT_SPEAKER_PATTERN))
    assert [part[3] for part in parts] == [None, '女', '男']
    for part in parts:
        assert reference[part[5]:part[6]] == part[2]
    rows, _ = audit([unit('よろしくお願いしますはいこちらこそお願いします')], reference)
    assert len(rows) == 1
    assert rows[0]['category'] == 'different_labelled_speakers'
    assert rows[0]['reference_lines'] == '1 | 1'
    assert rows[0]['reference_ranges'] == f'L1:{parts[1][5]}-{parts[1][6]} | L1:{parts[2][5]}-{parts[2][6]}'


def test_label_inside_quotation_does_not_start_a_turn_and_is_reported():
    from jp_learning_platform.cross_speaker_merge_audit import reference_lines
    reference = '女：「男：こんにちは」と書いてあります。男：本当ですね。'
    parts = reference_lines(reference, re.compile(DEFAULT_SPEAKER_PATTERN))
    assert [part[3] for part in parts] == ['女', '男']
    _, summary = audit([], reference)
    assert [(item['line'], item['label']) for item in summary['ambiguous_reference_labels']] == [(1, '男')]
    parts = reference_lines('女："男：こんにちは"と言いました。男：本当ですね。', re.compile(DEFAULT_SPEAKER_PATTERN))
    assert [part[3] for part in parts] == ['女', '男']


def test_same_turn_sentence_cut_is_review_candidate_with_exact_original_coordinates():
    from jp_learning_platform.cross_speaker_merge_audit import same_turn_split_candidates
    reference = '題干。女：資料を集めて、次に発表の準備をします。男：分かりました。'
    units = [unit('資料を集めて', 0), unit('次に発表の準備をします', 1)]
    rows, counts = same_turn_split_candidates(units, reference)
    assert counts['review_candidates'] == 1
    row = rows[0]
    assert row['speaker_label'] == '女' and row['reference_line'] == 1
    assert reference[row['reference_start_char']:row['reference_end_char']] == '資料を集めて、次に発表の準備をします'
    assert reference[row['reference_boundary_before_char']:row['reference_boundary_after_char']] == '、'
    assert row['human_label'] == ''


def test_same_turn_sentence_cut_skips_repeated_text_and_terminal_boundaries():
    from jp_learning_platform.cross_speaker_merge_audit import same_turn_split_candidates
    units = [unit('資料を集めて', 0), unit('次に発表の準備をします', 1)]
    repeated = '女：資料を集めて次に発表の準備をします。男：資料を集めて次に発表の準備をします。'
    rows, counts = same_turn_split_candidates(units, repeated)
    assert rows == [] and counts['ambiguous_match'] == 1
    rows, counts = same_turn_split_candidates(units, '女：資料を集めて。次に発表の準備をします。')
    assert rows == [] and counts['no_exact_match'] == 1


def test_stage_trace_uses_overlapping_units_and_rejects_other_runs(tmp_path):
    from jp_learning_platform.cross_speaker_merge_audit import stage_trace
    path = tmp_path / 'stage.json'
    path.write_text('{}', encoding='utf-8')
    identity = {'run_name': 'run-1', 'source_path': 'audio.mp3'}
    artifact = {**identity, 'stage': 'build', 'context': {'document': {
        'segments': [], 'subtitles': [
            {'index': 1, 'text': '前半', 'time_range': {'start_seconds': 1, 'end_seconds': 2}},
            {'index': 2, 'text': '後半', 'time_range': {'start_seconds': 2, 'end_seconds': 3}},
            {'index': 3, 'text': '別の場面', 'time_range': {'start_seconds': 4, 'end_seconds': 5}},
        ]}}}
    rows = [{'id': 'seg-1-0', 'start_seconds': 1.5, 'end_seconds': 2.5}]
    trace = stage_trace(rows, identity, [(path, artifact)])
    assert [u['text'] for u in trace[0]['stages'][0]['overlapping_units']] == ['前半', '後半']
    with pytest.raises(ValueError, match='same run'):
        stage_trace(rows, identity, [(path, {**artifact, 'run_name': 'other'})])
    with pytest.raises(ValueError, match='requires a source artifact'):
        stage_trace(rows, {}, [(path, artifact)])


def test_unaligned_units_are_listed_not_counted_as_clean():
    rows, summary = audit([unit('まったく関係のない文章がここにあります')], REFERENCE)
    assert rows == [] and summary['counts']['unaligned'] == 1
    assert summary['unaligned'][0]['id'] == 'cue-0'


def test_one_matched_character_run_is_not_enough_to_claim_a_second_line():
    rows, _ = audit([unit('今のスタッフの人数では対応が難しそうですがや')], REFERENCE, min_chars=4)
    assert rows == []


def test_speaker_label_parsing_handles_full_width_digits():
    pattern = re.compile(DEFAULT_SPEAKER_PATTERN)
    assert split_speaker('男１：今の', pattern) == ('男1', '今の')
    assert split_speaker('問題３　店', pattern) == (None, '問題３　店')


def test_units_from_final_json_and_stage_artifact():
    kind, units = units_from_artifact({'subtitles': [{'text': 'あ', 'start_seconds': 1.0, 'end_seconds': 2.0}]})
    assert kind == 'subtitles' and units[0]['start_seconds'] == 1.0
    stage = {'context': {'document': {'segments': [{'position': 7, 'sentences': [
        {'text': 'い', 'time_range': {'start_seconds': 3.0, 'end_seconds': 4.0}}]}]}}}
    kind, units = units_from_artifact(stage)
    assert kind == 'sentences' and units[0]['id'] == 'seg-7-0'
    with pytest.raises(ValueError):
        units_from_artifact({})


def test_cli_writes_csv_and_summary_and_refuses_overwrite(tmp_path):
    artifact = tmp_path / 'out.json'
    artifact.write_text(json.dumps({'schema_version': '1.8', 'subtitles': [
        {'text': '席と席の間が狭くなってしまいますよねうーんそうですね',
         'start_seconds': 2325.0, 'end_seconds': 2331.0}]}), encoding='utf-8')
    reference = tmp_path / 'ref.md'
    reference.write_text(REFERENCE, encoding='utf-8')
    csv_path, summary_path = tmp_path / 'm.csv', tmp_path / 'm.json'
    assert main([str(artifact), str(reference), '--output-csv', str(csv_path), '--output-summary', str(summary_path)]) == 0
    with csv_path.open(encoding='utf-8-sig', newline='') as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 1 and rows[0]['speakers'] == '男2 / 男1' and rows[0]['matched_spans'].startswith('L5:')
    summary = json.loads(summary_path.read_text(encoding='utf-8'))
    assert summary['unit_kind'] == 'subtitles' and summary['provenance']['schema_version'] == '1.8'
    with pytest.raises(SystemExit):
        main([str(artifact), str(reference), '--output-csv', str(csv_path), '--output-summary', str(tmp_path / 'x.json')])


def test_cli_outputs_sentence_internal_split_candidates(tmp_path):
    artifact = tmp_path / 'out.json'
    artifact.write_text(json.dumps({'schema_version': '1.5', 'subtitles': [
        {'text': '資料を集めて', 'start_seconds': 1, 'end_seconds': 2},
        {'text': '次に発表の準備をします', 'start_seconds': 2, 'end_seconds': 4},
    ]}), encoding='utf-8')
    reference = tmp_path / 'ref.md'
    reference.write_text('女：資料を集めて、次に発表の準備をします。', encoding='utf-8')
    merge, split, summary = tmp_path / 'merge.csv', tmp_path / 'split.csv', tmp_path / 'summary.json'
    assert main([str(artifact), str(reference), '--output-csv', str(merge),
                 '--output-split-csv', str(split), '--output-summary', str(summary)]) == 0
    rows = list(csv.DictReader(split.open(encoding='utf-8-sig', newline='')))
    assert len(rows) == 1 and rows[0]['speaker_label'] == '女'
    assert json.loads(summary.read_text())['sentence_internal_cut_candidates']['review_candidates'] == 1


def test_quotation_state_is_shared_by_parsing_and_reporting():
    from jp_learning_platform.cross_speaker_merge_audit import quotation_state
    inside, unclosed = quotation_state('女：「男：こんにちは」です')
    assert inside[2] is True and inside[10] is False and unclosed is False
    inside, unclosed = quotation_state('女："男：こんにちは"と言う')
    assert inside[3] is True and unclosed is False


def test_unclosed_quotation_hides_later_labels_but_is_reported_not_silently_lost():
    from jp_learning_platform.cross_speaker_merge_audit import reference_lines
    reference = '女：「聞いてください。男：本当ですね。'
    parts = reference_lines(reference, re.compile(DEFAULT_SPEAKER_PATTERN))
    assert [part[3] for part in parts] == ['女']
    _, summary = audit([], reference)
    assert [(i['label'], i['reason']) for i in summary['ambiguous_reference_labels']] == [('男', 'unclosed_quotation')]


def test_closed_quotation_before_a_later_unclosed_one_is_not_mislabelled():
    reference = '女：「男：はい。」次に「未完。女：続き'
    _, summary = audit([], reference)
    assert [(item['label'], item['reason']) for item in summary['ambiguous_reference_labels']] == [
        ('男', 'inside_quotation'), ('女', 'unclosed_quotation')]


def test_closed_inner_quote_inside_unclosed_outer_quote_remains_ambiguous():
    _, summary = audit([], '女：「説明『男：はい。』の続き')
    assert [(item['label'], item['reason']) for item in summary['ambiguous_reference_labels']] == [
        ('男', 'unclosed_quotation')]
