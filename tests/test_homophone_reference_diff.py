from types import SimpleNamespace

from jp_learning_platform.homophone_reference_diff import (
    align_sentence, fold, main, reference_diff, to_hiragana,
)

VOCAB = {'取り方': 'とりかた', '採り方': 'とりかた', '蜂蜜': 'はちみつ', 'ハチミツ': 'はちみつ', '開け': 'あけ',
         '空け': 'あけ', '開く': 'ひらく', '空く': 'あく', '席': 'せき', '送る': 'おくる', '作る': 'つくる'}
DICTIONARY = {'開く': {'ひらく', 'あく'}, '空く': {'あく'}}


class FakeAnalyzer:
    """Greedy longest-match segmentation over VOCAB; any other character is its own morpheme."""
    def analyze(self, text):
        out, i = [], 0
        while i < len(text):
            for size in range(min(4, len(text) - i), 0, -1):
                piece = text[i:i + size]
                if piece in VOCAB or size == 1:
                    out.append(SimpleNamespace(surface=piece, reading=VOCAB.get(piece, piece), start=i, end=i + size,
                                               part_of_speech=()))
                    i += size
                    break
        return out


def lookup(surface):
    return DICTIONARY.get(surface, set())


def artifacts(sentences, decisions=(), audits=()):
    segments = [{'position': n, 'sentences': [{'text': t}]} for n, t in enumerate(sentences)]
    source = {'context': {'document': {'segments': segments}}}
    stage = {'data': {'decisions': list(decisions), 'candidate_generation_audits': list(audits)}}
    return source, stage


def run(sentences, reference, **kwargs):
    source, stage = artifacts(sentences, **kwargs)
    return reference_diff(source, stage, reference, FakeAnalyzer(), lookup, reference_name='ref.md')


def test_fold_drops_punctuation_and_keeps_original_offsets():
    folded, origin = fold('蜂蜜 の、取り方。')
    assert folded == '蜂蜜の取り方' and origin == [0, 1, 3, 5, 6, 7]
    assert to_hiragana('ハチミツ') == 'はちみつ'


def test_same_reading_difference_is_listed_with_exact_coordinates():
    rows, summary = run(['3.蜂蜜の取り方'], '3.蜂蜜の採り方\nほかの行')
    assert [(r['target_surface'], r['candidate'], r['category']) for r in rows] == [('取り方', '採り方', 'same_reading')]
    row = rows[0]
    assert row['start_char'] == 5 and row['source_sentence'] == '3.蜂蜜の取り方' and row['reference_line'] == 1
    assert row['orthography'] == 'kanji_vs_kanji' and row['formal_outcome'] == 'no_formal_record'
    assert row['human_label'] == ''  # the table never labels anything for the reviewer
    assert summary['counts']['same_reading'] == 1


def test_orthography_only_difference_is_tagged_not_dropped():
    rows, _ = run(['蜂蜜の取り方を教えます'], 'ハチミツの取り方を教えます')
    assert rows[0]['target_surface'] == '蜂蜜' and rows[0]['orthography'] == 'kana_vs_kanji'


def test_different_reading_is_counted_but_not_listed():
    rows, summary = run(['先に席でメールを送る'], '先に席でメールを作る')
    assert rows == [] and summary['counts']['different_reading'] == 1


def test_dictionary_alternative_reading_is_a_separate_category():
    rows, summary = run(['席が開くのを待つ'], '席が空くのを待つ')
    assert [r['category'] for r in rows] == ['dictionary_alternative_reading']
    assert summary['counts']['dictionary_alternative_reading'] == 1


def test_formal_outcomes_distinguish_fixed_kept_and_audit_only():
    decision = {'segment_position': 0, 'sentence_index': 0, 'target_start': 2, 'target_end': 4, 'accepted': True,
                'original_text': '開け', 'selected_text': '空け', 'reason': 'ok'}
    rows, _ = run(['席を開けて'], '席を空けて', decisions=[decision])
    assert rows[0]['formal_outcome'] == 'formal_fixed' and rows[0]['formal_detail'] == '開け->空け'
    kept = dict(decision, accepted=False, selected_text='開け', reason='candidate_score_too_low')
    rows, _ = run(['席を開けて'], '席を空けて', decisions=[kept])
    assert rows[0]['formal_outcome'] == 'formal_kept' and rows[0]['formal_detail'] == 'candidate_score_too_low'
    audit = {'segment_position': 0, 'sentence_index': 0, 'target_start': 2, 'target_end': 4,
             'reason': 'inflected_candidate_not_generated'}
    rows, _ = run(['席を開けて'], '席を空けて', audits=[audit])
    assert rows[0]['formal_outcome'] == 'formal_audit_only'
    other = dict(decision, selected_text='明け')
    rows, _ = run(['席を開けて'], '席を空けて', decisions=[other])
    assert rows[0]['formal_outcome'] == 'formal_changed_other'


def test_unaligned_sentences_are_counted_not_guessed():
    rows, summary = run(['まったく別の文章です'], '席を空けて\n蜂蜜の取り方')
    assert rows == [] and summary['counts']['unaligned_sentences'] == 1


def test_sentence_spanning_two_reference_lines_reports_the_right_line():
    rows, _ = run(['蜂蜜の取り方 席を開けて'], '蜂蜜の取り方\n席を空けて')
    assert [(r['target_surface'], r['reference_line']) for r in rows] == [('開け', 2)]


def test_existing_output_files_are_never_overwritten(tmp_path, capsys):
    import pytest
    existing = tmp_path / 'a.csv'
    existing.write_text('x')
    with pytest.raises(SystemExit):
        main([str(tmp_path / 'i.json'), str(tmp_path / 's.json'), str(tmp_path / 'r.md'),
              '--output-csv', str(existing), '--output-summary', str(tmp_path / 'b.json')])
    assert 'already exists' in capsys.readouterr().err


def test_rows_carry_alignment_evidence_for_the_reviewer():
    rows, summary = run(['蜂蜜の取り方を教えます'], '蜂蜜の採り方を教えます')
    assert rows[0]['alignment_coverage'] >= 0.6 and rows[0]['alignment_lines'] == 1
    assert 'alignment_coverage' in summary['note'] and summary['threshold'] == 0.6


def test_a_fragment_of_a_long_speaker_line_aligns_and_only_its_own_part_is_compared():
    reference = '男：あと残っているのは関係者に発表会の案内メールを送ることとポスターの作成かな？案内のメールは僕らから送ることになってるからポスターを頼める？'
    rows, summary = run(['関係者に発表会の案内メールを作ることと'], reference)
    assert rows == [] and summary['counts']['different_reading'] == 1   # 作る/送る differ in reading
    rows, _ = run(['案内のメールは僕らから送ることになってるからポスターを頼む'], reference)
    assert rows == []   # 頼む vs 頼める differ in reading; the rest of the long line is not paired with the fragment


def test_real_sudachi_recovers_short_reference_with_two_spelling_differences():
    from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer
    source, stage = artifacts(['3.蜂蜜の取り方'])
    rows, summary = reference_diff(source, stage, '３．ハチミツの採り方', SudachiReadingAnalyzer(), lambda _: set())
    match = next(r for r in rows if r['target_surface'] == '取り方')
    assert (match['candidate'], match['start_char'], match['reference_line']) == ('採り方', 5, 1)
    assert match['alignment_method'] == 'unique_full_reading'
    assert summary['counts'].get('unaligned_sentences', 0) == 0


def test_repeated_reading_fallback_does_not_guess():
    from jp_learning_platform.homophone_reference_diff import _phonetic_alignment
    assert _phonetic_alignment('蜂蜜の取り方', FakeAnalyzer(), ['はちみつのとりかた'] * 2) is None


def test_morpheme_expansion_deduplicates_same_target_and_candidate():
    from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer
    source, stage = artifacts(['1 社員一人一人に電気を節約してほしい'])
    rows, summary = reference_diff(source, stage, '１．社員１人１人に電気を節約してほしい', SudachiReadingAnalyzer(), lambda _: set())
    matching = [r for r in rows if r['target_surface'] == '一人一人']
    assert len(matching) == 1
    assert matching[0]['orthography'] == 'mixed_or_numeric'
    assert summary['counts']['duplicate_spans_suppressed'] == 1


def test_formal_result_reconstructs_target_and_abstains_on_unmapped_boundaries():
    from jp_learning_platform.homophone_reference_diff import formal_outcome
    decision = {'segment_position': 0, 'sentence_index': 0, 'target_start': 2, 'target_end': 4,
                'accepted': True, 'original_text': '取り', 'selected_text': '採り'}
    assert formal_outcome([decision], [], 0, 0, 2, 5, '採り方', '取り方')[0] == 'formal_fixed'
    assert formal_outcome([decision], [], 0, 0, 3, 4, 'り', 'り')[0] == 'formal_ambiguous'
    assert formal_outcome([decision, decision], [], 0, 0, 2, 5, '採り方', '取り方')[0] == 'formal_ambiguous'


def test_unpaired_differences_are_counted_and_kept_with_text():
    # 「よく」 is only in the reference (insertion); 「とても」 is only in the transcript (deletion).
    rows, summary = run(['蜂蜜の取り方を教えます'], '蜂蜜の取り方をよく教えます')
    assert rows == [] and summary['counts']['skipped_insertion'] == 1
    assert summary['skipped_differences'][0]['reference'] == 'よく'
    rows, summary = run(['蜂蜜のとても取り方を教えます'], '蜂蜜の取り方を教えます')
    assert summary['counts']['skipped_deletion'] == 1
    item = summary['skipped_differences'][0]
    assert item['source'] == 'とても' and item['segment'] == 0 and item['reference_start_line'] == 1
    assert 'skipped_differences' in summary['note']


def test_long_replacement_is_counted_not_silently_dropped():
    from jp_learning_platform.homophone_reference_diff import diff_spans
    skipped = []
    assert diff_spans('前の話はぬねのひおわり', '前の話はゆよらるれろんアイウおわり', skipped) == []
    assert [item['kind'] for item in skipped] == ['long_replacement']
    assert skipped[0]['source'] == 'ぬねのひ'


def test_skipped_difference_reports_its_real_reference_line_and_coordinates():
    rows, summary = run(['蜂蜜の取り方 席を開けて'], '蜂蜜の取り方\n席をよく開けて')
    item = summary['skipped_differences'][0]
    assert item['kind'] == 'insertion' and item['reference_start_line'] == item['reference_end_line'] == 2
    assert item['reference_original'] == 'よく' and (item['reference_start'], item['reference_end']) == (2, 4)
    assert item['source_original'] == '' and item['alignment_method'] == 'surface'
    assert item['located'] is True


def test_difference_across_reference_lines_has_start_and_end_in_their_own_lines():
    reference = '男：蜂蜜の取りよ\n女：くく方席を開けて'
    _, summary = run(['蜂蜜の取り方席を開けて'], reference)
    item = next(i for i in summary['skipped_differences'] if i['kind'] == 'insertion')
    assert (item['reference_start_line'], item['reference_start']) == (1, 7)
    assert (item['reference_end_line'], item['reference_end']) == (2, 4)
    lines = reference.split('\n')
    # Original text, labels included, cut from the unmasked reference by those coordinates.
    assert item['reference_original'] == lines[0][7:] + '\n' + lines[1][:4] == 'よ\n女：くく'
    assert item['source_original'] == ''


def test_unlocatable_difference_is_marked_and_has_no_coordinates():
    rows, summary = run(['取り方蜂蜜'], 'とりかたはちみつ')
    item = summary['skipped_differences'][0]
    assert item['kind'] == 'no_common_block' and item['located'] is False
    assert 'reference_start' not in item and 'source_start' not in item
    assert (item['reference_start_line'], item['reference_end_line']) == (1, 1)
    assert item['source_original'] == '取り方蜂蜜' and item['reference_original'] == 'とりかたはちみつ'
    assert item['needs_alignment_review'] is True and item['alignment_method'] == 'unique_full_reading'


def test_speaker_labels_are_not_reported_as_inserted_text():
    reference = '男１：今のスタッフの人数では\n女：やっぱり席を増やす'
    rows, summary = run(['今のスタッフの人数ではやっぱり席を増やす'], reference)
    assert rows == [] and 'skipped_insertion' not in summary['counts']
    assert summary['skipped_differences'] == []


def test_long_or_unverified_alignment_is_flagged_for_review():
    _, summary = run(['蜂蜜の取り方を教えます'], '蜂蜜の取り方をこれはとても長い追加の説明文ですよ教えます')
    item = summary['skipped_differences'][0]
    assert item['kind'] == 'insertion' and item['needs_alignment_review'] is True
