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


# --- application modes -------------------------------------------------------------------------

def _decision(**over):
    base = {'segment_position': 0, 'sentence_index': 0, 'target_start': 2, 'target_end': 4, 'accepted': True,
            'original_text': '開け', 'selected_text': '空け', 'reason': 'ok'}
    base.update(over)
    return base


def _run_mode(decisions, mode=None, sentence='席を開けて', reference='席を空けて'):
    source, stage = artifacts([sentence], decisions=decisions)
    if mode is not None:
        stage['data']['application_mode'] = mode
    return reference_diff(source, stage, reference, FakeAnalyzer(), lookup, reference_name='ref.md')


def test_review_only_selected_decision_is_reported_as_not_applied_not_as_fixed():
    rows, summary = _run_mode([_decision(applied=False)], mode='review_only')
    assert rows[0]['formal_outcome'] == 'formal_selected_not_applied_matches_reference'
    assert rows[0]['formal_application'] == 'not_applied' and rows[0]['formal_detail'] == '開け->空け'
    assert summary['application_mode'] == 'review_only' and summary['application_mode_basis'] == 'recorded'
    assert summary['counts']['same_reading:formal_selected_not_applied_matches_reference'] == 1
    assert 'not evidence' in summary['note']
    rows, _ = _run_mode([_decision(selected_text='明け', applied=False)], mode='review_only')
    assert rows[0]['formal_outcome'] == 'formal_selected_not_applied_other'


def test_review_only_decision_without_applied_field_is_still_not_applied():
    rows, summary = _run_mode([_decision()], mode='review_only')
    assert rows[0]['formal_application'] == 'not_applied'
    assert summary['decision_application_basis'] == {'recorded_mode': 1}


def test_automatic_applied_decision_keeps_the_original_meaning():
    rows, summary = _run_mode([_decision(applied=True)], mode='automatic')
    assert rows[0]['formal_outcome'] == 'formal_fixed' and rows[0]['formal_application'] == 'applied'
    assert summary['decision_application_basis'] == {'recorded': 1}
    rows, _ = _run_mode([_decision(selected_text='明け', applied=True)], mode='automatic')
    assert rows[0]['formal_outcome'] == 'formal_changed_other'


def test_automatic_recorded_unapplied_selection_is_not_called_fixed():
    rows, _ = _run_mode([_decision(applied=False)], mode='automatic')
    assert rows[0]['formal_outcome'] == 'formal_selected_not_applied_matches_reference'


def test_legacy_artifact_is_labelled_as_inferred():
    rows, summary = _run_mode([_decision()])
    assert rows[0]['formal_outcome'] == 'formal_fixed'
    assert summary['application_mode'] == 'legacy_unrecorded' and summary['application_mode_basis'] == 'inferred_legacy'
    assert summary['decision_application_basis'] == {'inferred': 1}


def test_unknown_inconsistent_or_unsupported_application_state_raises_instead_of_guessing():
    import pytest
    from jp_learning_platform.homophone_artifact_mode import InconsistentApplicationError, UnknownApplicationModeError
    with pytest.raises(UnknownApplicationModeError):
        _run_mode([_decision()], mode='something_new')
    with pytest.raises(InconsistentApplicationError):
        _run_mode([_decision()], mode='automatic')                      # automatic without applied: unknown
    with pytest.raises(InconsistentApplicationError):
        _run_mode([_decision(applied=True)], mode='review_only')          # applied inside review_only


def test_mixed_application_state_on_one_target_abstains():
    from jp_learning_platform.homophone_reference_diff import formal_outcome
    a = _decision(applied=True, target_start=2, target_end=3, original_text='開', selected_text='空')
    b = _decision(applied=False, target_start=3, target_end=4, original_text='け', selected_text='く')
    outcome = formal_outcome([a, b], [], 0, 0, 2, 4, '空け', '開け')
    assert outcome == ('formal_ambiguous', 'mixed_application_state')


# --- input/output consistency with application modes -------------------------------------------

def _pair(output_text, decisions, mode):
    def doc(text):
        return {'context': {'document': {'segments': [{'position': 0, 'sentences': [{'text': text}]}]}}}
    stage = dict(doc(output_text), data={'decisions': decisions, 'application_mode': mode})
    return doc('席を開けて'), stage


def test_review_only_validation_requires_output_to_equal_input_and_default_still_refuses():
    import pytest
    from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output
    source, stage = _pair('席を開けて', [_decision(applied=False)], 'review_only')
    _validate_input_matches_output(source, stage, allow_review_only=True)
    with pytest.raises(ValueError, match='review_only'):
        _validate_input_matches_output(source, stage)
    source, stage = _pair('席を空けて', [_decision(applied=False)], 'review_only')
    with pytest.raises(ValueError, match='not the homophone stage input'):
        _validate_input_matches_output(source, stage, allow_review_only=True)


def test_validation_rebuilds_from_applied_decisions_not_from_accepted():
    import pytest
    from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output
    # automatic run: accepted but recorded as not applied -> output must equal input.
    source, stage = _pair('席を開けて', [_decision(applied=False)], 'automatic')
    _validate_input_matches_output(source, stage, allow_review_only=True)
    source, stage = _pair('席を空けて', [_decision(applied=True)], 'automatic')
    _validate_input_matches_output(source, stage, allow_review_only=True)
    source, stage = _pair('席を開けて', [_decision(applied=True)], 'automatic')
    with pytest.raises(ValueError, match='not the homophone stage input'):
        _validate_input_matches_output(source, stage, allow_review_only=True)
    from jp_learning_platform.homophone_artifact_mode import InconsistentApplicationError
    source, stage = _pair('席を空けて', [_decision()], 'automatic')      # applied missing: unknown
    with pytest.raises(InconsistentApplicationError):
        _validate_input_matches_output(source, stage, allow_review_only=True)


def test_main_accepts_a_review_only_run_and_rejects_a_mismatched_pair(tmp_path, monkeypatch, capsys):
    import json
    import pytest
    from jp_learning_platform import homophone_reference_diff as module
    from jp_learning_platform.infrastructure import homophone_resolver
    monkeypatch.setattr(homophone_resolver, 'SudachiReadingAnalyzer', FakeAnalyzer)
    monkeypatch.setattr(module, '_sudachi_dictionary_readings', lambda: lookup)

    def write(name, payload):
        path = tmp_path / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        return path

    def artifact(stage_name, text, **extra):
        return {'run_name': 'r', 'source_path': 'a.wav', 'status': 'succeeded', 'stage': stage_name,
                'context': {'document': {'segments': [{'position': 0, 'sentences': [{'text': text}]}]}}, **extra}

    source = write('02.json', artifact('whisperx-alignment', '席を開けて'))
    good = write('04.json', artifact('homophone-resolution', '席を開けて',
                 data={'application_mode': 'review_only', 'decisions': [_decision(applied=False)]}))
    reference = write('ref.md', '席を空けて')
    assert module.main([str(source), str(good), str(reference), '--output-csv', str(tmp_path / 'o.csv'),
                        '--output-summary', str(tmp_path / 'o.json')]) == 0
    summary = json.loads((tmp_path / 'o.json').read_text(encoding='utf-8'))
    assert summary['application_mode'] == 'review_only'
    assert 'formal_application' in (tmp_path / 'o.csv').read_text(encoding='utf-8-sig').splitlines()[0]
    bad = write('04bad.json', artifact('homophone-resolution', '席を空けて',
                data={'application_mode': 'review_only', 'decisions': [_decision(applied=False)]}))
    with pytest.raises(SystemExit):
        module.main([str(source), str(bad), str(reference), '--output-csv', str(tmp_path / 'p.csv'),
                     '--output-summary', str(tmp_path / 'p.json')])
    assert 'not the homophone stage input' in capsys.readouterr().err


# --- near-reading grouping ---------------------------------------------------------------------

def test_near_reading_evidence_records_units_distance_and_basis():
    from jp_learning_platform.homophone_reference_diff import near_reading_evidence, NEAR_READING_BASIS
    one = near_reading_evidence('おかね', 'おかげ')
    assert one['near'] is True and one['distance'] == 1 and one['unit_basis'] == NEAR_READING_BASIS
    assert (one['transcript_units'], one['reference_units']) == ('おかね', 'おかけ')      # voicing mark removed
    assert near_reading_evidence('おくる', 'つくる')['near'] is True                    # one unit differs: ordinary words qualify too
    assert near_reading_evidence('おかね', 'おくる')['near'] is False                   # two units differ
    assert near_reading_evidence('', 'おかげ') is None and near_reading_evidence('おかね', '') is None
    assert near_reading_evidence('か', 'が')['distance'] == 0                            # coarse: voicing is merged


class KanaAnalyzer:
    """Each listed surface is one morpheme with a fixed reading; other characters stand for themselves."""
    READINGS = {'お金': 'おかね', 'おかげ': 'おかげ', '席': 'せき', '送る': 'おくる', '作る': 'つくる'}

    def analyze(self, text):
        out, i = [], 0
        while i < len(text):
            for size in range(min(3, len(text) - i), 0, -1):
                piece = text[i:i + size]
                if piece in self.READINGS or size == 1:
                    out.append(SimpleNamespace(surface=piece, reading=self.READINGS.get(piece, piece), start=i,
                                               end=i + size, part_of_speech=()))
                    i += size
                    break
        return out


def run_kana(sentences, reference, **kwargs):
    source, stage = artifacts(sentences)
    return reference_diff(source, stage, reference, KanaAnalyzer(), lookup, reference_name='ref.md', **kwargs)


def test_near_reading_goes_to_the_summary_and_not_to_the_csv_rows_by_default():
    rows, summary = run_kana(['昨日店の紹介記事が出たお金かもね'], '昨日店の紹介記事が出たおかげかもね')
    assert rows == []
    near = summary['near_reading_rows']
    assert [(r['target_surface'], r['candidate'], r['category']) for r in near] == [('お金', 'おかげ', 'near_reading')]
    assert near[0]['near_reading_distance'] == 1 and near[0]['near_reading_units_reference'] == 'おかけ'
    assert near[0]['human_label'] == '' and summary['near_reading_rows_in_csv'] is False
    counts = summary['counts']
    assert counts['near_reading'] == 1 and counts['different_reading'] == 1      # a subset, not a replacement
    assert 'subset of the different_reading count' in summary['note']


def test_near_reading_rows_enter_the_csv_rows_only_when_requested():
    rows, summary = run_kana(['昨日店の紹介記事が出たお金かもね'], '昨日店の紹介記事が出たおかげかもね', include_near_rows=True)
    assert [r['category'] for r in rows] == ['near_reading'] and summary['near_reading_rows_in_csv'] is True
    assert set(rows[0]) <= set(__import__('jp_learning_platform.homophone_reference_diff', fromlist=['FIELDS']).FIELDS)


def test_a_two_unit_reading_difference_stays_only_counted():
    rows, summary = run_kana(['先に席でメールを送る'], '先に席でメールを席る')
    assert rows == [] and summary['near_reading_rows'] == []
    assert summary['counts']['different_reading'] == 1 and 'near_reading' not in summary['counts']


def test_same_and_dictionary_alternative_rows_are_unchanged_by_the_grouping():
    rows, summary = run(['3.蜂蜜の取り方'], '3.蜂蜜の採り方\nほかの行')
    assert [r['category'] for r in rows] == ['same_reading'] and summary['near_reading_rows'] == []
    assert rows[0].get('near_reading_distance') is None


def test_near_reading_outcome_uses_the_application_mode():
    decision = {'segment_position': 0, 'sentence_index': 0, 'target_start': 11, 'target_end': 13, 'accepted': True,
                'original_text': 'お金', 'selected_text': 'おかげ', 'reason': 'ok', 'applied': False}
    source, stage = artifacts(['昨日店の紹介記事が出たお金かもね'], decisions=[decision])
    stage['data']['application_mode'] = 'review_only'
    _, summary = reference_diff(source, stage, '昨日店の紹介記事が出たおかげかもね', KanaAnalyzer(), lookup)
    row = summary['near_reading_rows'][0]
    assert row['formal_outcome'] == 'formal_selected_not_applied_matches_reference'
    assert row['formal_application'] == 'not_applied'


def test_a_one_unit_difference_between_ordinary_words_is_grouped_as_near():
    # 送る/作る differ by one reading unit, so the grouping is coarse; it is not a claim about errors.
    rows, summary = run_kana(['先に席でメールを送る'], '先に席でメールを作る')
    assert rows == [] and [r['category'] for r in summary['near_reading_rows']] == ['near_reading']
    assert summary['counts']['different_reading'] == 1 and summary['counts']['near_reading'] == 1


# --- optional target trace ---------------------------------------------------------------------

SENTENCE = '昨日店の紹介記事が出たお金かもね'
REFERENCE = '昨日店の紹介記事が出たおかげかもね'


class TraceAnalyzer(KanaAnalyzer):
    """Like KanaAnalyzer, but お金 and 送る carry a content part of speech."""
    READINGS = {**KanaAnalyzer.READINGS, 'お金': 'おかね'}

    def analyze(self, text):
        out = []
        for m in super().analyze(text):
            if m.surface in ('お金', '送る'):
                m = SimpleNamespace(surface=m.surface, reading=m.reading, start=m.start, end=m.end,
                                    part_of_speech=('名詞', '普通名詞', '一般'))
            out.append(m)
        return out


def _trace_run(trace, words=None, audits=None, shadows=None, sentence=SENTENCE, reference=REFERENCE):
    source, stage = artifacts([sentence])
    if words is not None:
        source['context']['document']['segments'][0]['sentences'][0]['words'] = words
    stage['data']['candidate_generation_audits'] = audits or []
    stage['data']['shadow_candidates'] = shadows or []
    _, summary = reference_diff(source, stage, reference, TraceAnalyzer(), lookup, trace=trace)
    return summary['near_reading_rows']


def _words(confidence):
    return [{'text': 'お金', 'confidence': confidence}]


def test_trace_is_absent_unless_requested_and_present_on_every_listed_row():
    assert 'target_trace' not in _trace_run(None)[0]
    row = _trace_run(_tracer(), words=_words(0.89))[0]
    assert row['target_trace']['requested'] is True


def _tracer(lookup=None):
    from jp_learning_platform.homophone_reference_diff import TargetTrace
    return TargetTrace(TraceAnalyzer(), lookup=lookup)


def test_trace_reports_mapping_eligibility_confidence_and_gate_with_the_real_functions():
    trace = _trace_run(_tracer(), words=_words(0.89))[0]['target_trace']
    assert trace['mapping'] == 'unique_morpheme' and trace['surface'] == 'お金' and trace['eligible'] is True
    assert trace['asr_confidence'] == 0.89 and trace['audit_gate_confidence_condition_met'] is False
    assert 'min_token_chars=' in trace['eligible_basis'] and 'not a restoration' in trace['provenance']
    low = _trace_run(_tracer(), words=_words(0.5))[0]['target_trace']
    assert low['audit_gate_confidence_condition_met'] is True               # at or below the gate
    none = _trace_run(_tracer())[0]['target_trace']                           # no word data in the saved input
    assert none['asr_confidence'] is None and none['audit_gate_confidence_condition_met'] is None
    assert 'generation_audit_recorded_if_no_candidate' not in trace          # no combined verdict


def test_audit_gate_conditions_are_reported_separately_for_inflected_and_proper_nouns():
    from jp_learning_platform.homophone_reference_diff import TargetTrace

    class Pos(KanaAnalyzer):
        READINGS = {'走る': 'はしる', '東京': 'とうきょう'}

        def analyze(self, text):
            kinds = {'走る': ('動詞', '一般', '*', '*', '五段-ラ行', '連体形-一般'), '東京': ('名詞', '固有名詞', '地名', '一般')}
            return [SimpleNamespace(surface=m.surface, reading=m.reading, start=m.start, end=m.end,
                                    part_of_speech=kinds.get(m.surface, ())) for m in super().analyze(text)]
    tracer = TargetTrace(Pos())
    words = [{'text': '走る', 'confidence': 0.95}, {'text': '東京', 'confidence': 0.95}]
    verb = tracer.describe({'text': '走る', 'words': words}, 0, 0, 0, 2, [], [], [])
    assert verb['audit_gate_confidence_condition_met'] is False            # high confidence
    assert verb['audit_gate_inflected_content_word'] is True and verb['audit_gate_proper_noun'] is False
    place = tracer.describe({'text': '東京', 'words': words}, 0, 0, 0, 2, [], [], [])
    assert place['audit_gate_confidence_condition_met'] is False
    assert place['audit_gate_proper_noun'] is True and place['audit_gate_inflected_content_word'] is False
    plain = _trace_run(_tracer(), words=_words(0.95))[0]['target_trace']
    assert (plain['audit_gate_inflected_content_word'], plain['audit_gate_proper_noun']) == (False, False)


def test_lookup_states_distinguish_not_requested_empty_found_failed_and_not_unique():
    states = {}
    states['not_requested'] = _trace_run(_tracer(), words=_words(0.89))[0]['target_trace']['candidate_lookup']
    states['empty'] = _trace_run(_tracer(lambda target: ()), words=_words(0.89))[0]['target_trace']['candidate_lookup']
    seen = []
    states['ok'] = _trace_run(_tracer(lambda target: seen.append(target) or ('お金',)),
                              words=_words(0.89))[0]['target_trace']['candidate_lookup']

    def broken(target):
        raise RuntimeError('model unavailable')
    states['failed'] = _trace_run(_tracer(broken), words=_words(0.89))[0]['target_trace']['candidate_lookup']
    assert states['not_requested'] == {'state': 'not_requested', 'candidates': None}
    assert states['empty'] == {'state': 'ok_empty', 'candidates': []}
    assert states['ok'] == {'state': 'ok', 'candidates': ['お金']}
    assert states['failed']['state'] == 'failed' and states['failed']['candidates'] is None
    assert states['failed']['error_type'] == 'RuntimeError'
    assert (seen[0].text, seen[0].reading, seen[0].start, seen[0].end) == ('お金', 'おかね', 11, 13)


def test_lookup_is_not_called_for_a_span_that_is_not_one_morpheme_or_not_eligible():
    calls = []
    tracer = _tracer(lambda target: calls.append(target) or ())
    # A two-morpheme span: the source side covers 席 and で.
    rows = _trace_run(tracer, sentence='先に席でメールを送る', reference='先に席でメールを作る')
    assert rows and rows[0]['target_trace']['candidate_lookup']['state'] == 'ok_empty'   # 送る is one morpheme
    calls.clear()
    from jp_learning_platform.homophone_reference_diff import TargetTrace
    strict = TargetTrace(TraceAnalyzer(), lookup=lambda t: calls.append(t) or (), min_token_chars=5)
    row = _trace_run(strict, words=_words(0.89))[0]['target_trace']
    assert row['eligible'] is False and row['candidate_lookup']['state'] == 'not_eligible' and calls == []
    multi = TargetTrace(TraceAnalyzer(), lookup=lambda t: calls.append(t) or ())
    trace = multi.describe({'text': SENTENCE}, 0, 0, 10, 13, [], [], [])         # spans two morphemes
    assert trace['mapping'] == 'not_unique' and trace['candidate_lookup']['state'] == 'not_unique_mapping' and calls == []


def test_trace_quotes_the_recorded_audits_shadow_candidates_and_decisions_at_the_position():
    audits = [{'segment_position': 0, 'sentence_index': 0, 'target_start': 11, 'target_end': 13,
               'surface': 'お金', 'reason': 'no_same_reading_lexical_candidate', 'status': 'skipped'},
              {'segment_position': 0, 'sentence_index': 0, 'target_start': 0, 'target_end': 2, 'surface': '昨日',
               'reason': 'elsewhere', 'status': 'skipped'}]
    shadows = [{'segment_position': 0, 'sentence_index': 0, 'target_start': 11, 'target_end': 13, 'surface': 'お金',
                'strategy': 'single_character', 'generated_candidates': ['x'], 'filtered_out_candidates': []}]
    trace = _trace_run(_tracer(), words=_words(0.89), audits=audits, shadows=shadows)[0]['target_trace']
    assert [a['reason'] for a in trace['recorded_audits']] == ['no_same_reading_lexical_candidate']
    assert (trace['recorded_audits'][0]['target_start'], trace['recorded_audits'][0]['target_end'],
            trace['recorded_audits'][0]['range_match']) == (11, 13, 'exact')
    assert trace['recorded_shadow_candidates'][0]['strategy'] == 'single_character'
    assert trace['recorded_decisions'] == []
    # An adjacent target that only overlaps the span is kept, but labelled and with its own range.
    neighbour = [{'segment_position': 0, 'sentence_index': 0, 'target_start': 12, 'target_end': 15, 'surface': 'かも',
                  'reason': 'neighbour', 'status': 'skipped'}]
    overlap = _trace_run(_tracer(), words=_words(0.89), audits=neighbour)[0]['target_trace']['recorded_audits']
    assert overlap == [{'reason': 'neighbour', 'status': 'skipped', 'surface': 'かも', 'target_start': 12,
                        'target_end': 15, 'range_match': 'overlap_only'}]
    touching = [{'segment_position': 0, 'sentence_index': 0, 'target_start': 13, 'target_end': 15, 'surface': 'かも',
                 'reason': 'adjacent', 'status': 'skipped'}]
    assert _trace_run(_tracer(), words=_words(0.89), audits=touching)[0]['target_trace']['recorded_audits'] == []
    assert _trace_run(_tracer(), words=_words(0.89))[0]['target_trace']['recorded_audits'] == []


def test_main_writes_the_trace_as_json_in_the_csv_when_requested(tmp_path, monkeypatch):
    import json
    from jp_learning_platform import homophone_reference_diff as module
    from jp_learning_platform.infrastructure import homophone_resolver
    monkeypatch.setattr(homophone_resolver, 'SudachiReadingAnalyzer', TraceAnalyzer)
    monkeypatch.setattr(module, '_sudachi_dictionary_readings', lambda: lookup)

    def write(name, payload):
        path = tmp_path / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        return path

    def artifact(stage_name, **extra):
        return {'run_name': 'r', 'source_path': 'a.wav', 'status': 'succeeded', 'stage': stage_name,
                'context': {'document': {'segments': [{'position': 0, 'sentences': [
                    {'text': SENTENCE, 'words': [{'text': 'お金', 'confidence': 0.89}]}]}]}}, **extra}

    source = write('02.json', artifact('whisperx-alignment'))
    stage = write('04.json', artifact('homophone-resolution', data={'application_mode': 'review_only', 'decisions': []}))
    reference = write('ref.md', REFERENCE)
    assert module.main([str(source), str(stage), str(reference), '--output-csv', str(tmp_path / 'a.csv'),
                        '--output-summary', str(tmp_path / 'a.json'), '--trace-targets',
                        '--include-near-reading-rows']) == 0
    import csv
    with (tmp_path / 'a.csv').open(encoding='utf-8-sig', newline='') as file:
        rows = list(csv.DictReader(file))
    trace = json.loads(rows[0]['target_trace'])
    assert trace['candidate_lookup']['state'] == 'not_requested' and trace['asr_confidence'] == 0.89
    assert module.main([str(source), str(stage), str(reference), '--output-csv', str(tmp_path / 'b.csv'),
                        '--output-summary', str(tmp_path / 'b.json')]) == 0
    assert (tmp_path / 'b.csv').read_text(encoding='utf-8-sig').count('target_trace') == 1      # header only
