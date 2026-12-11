import pytest

from jp_learning_platform.homophone_artifact_mode import (
    AUTOMATIC, LEGACY_UNRECORDED, REVIEW_ONLY, InconsistentApplicationError,
    UnknownApplicationModeError, artifact_mode, decision_applied,
)
from experiments.export_homophone_acceptances import check_provenance, export
from test_export_homophone_acceptances import aligned_like, artifact


def with_mode(value, mode=None, **decision_fields):
    value = {**value, 'run_name': 'r', 'source_path': 'a.mp3'}
    if mode is not None:
        value['data'] = {**value['data'], 'application_mode': mode}
        for decision in value['data']['decisions']:
            decision['applied'] = False
    value['data']['decisions'][0].update(decision_fields)
    return value


def test_missing_mode_is_a_labelled_historical_inference():
    assert artifact_mode(artifact('全年のデータ')) == (LEGACY_UNRECORDED, 'inferred_legacy')
    decision = artifact('全年のデータ')['data']['decisions'][0]
    assert decision_applied(decision, LEGACY_UNRECORDED) == (True, 'inferred')


def test_unknown_recorded_mode_is_refused_not_guessed():
    with pytest.raises(UnknownApplicationModeError):
        artifact_mode(with_mode(artifact('x'), 'something_new'))
    with pytest.raises(UnknownApplicationModeError):
        export(with_mode(artifact('全年のデータ'), 'something_new'))


def test_recorded_applied_field_wins_and_contradictions_are_errors():
    decision = artifact('x')['data']['decisions'][0]
    assert decision_applied({**decision, 'applied': False}, AUTOMATIC) == (False, 'recorded')
    with pytest.raises(InconsistentApplicationError):
        decision_applied({**decision, 'applied': True}, REVIEW_ONLY)
    with pytest.raises(InconsistentApplicationError):
        decision_applied({**decision, 'accepted': False, 'applied': True}, AUTOMATIC)


def test_review_only_exports_candidate_without_claiming_it_was_applied():
    # The transcript is unchanged: the "after" sentence still contains the original word.
    homophone = with_mode(artifact('前年のデータ'), REVIEW_ONLY, applied=False)
    record = export(homophone, aligned=artifact('前年のデータ'),
                    final={'segments': []})[0][0]
    assert record['applied'] is False and record['application_mode'] == REVIEW_ONLY
    assert record['target_matches_after'] is None
    assert record['downstream'] == {'status': 'not_applied'}


def test_provenance_of_a_review_only_artifact_expects_an_unchanged_transcript():
    homophone = with_mode(artifact('前年のデータ'), REVIEW_ONLY)
    assert check_provenance(homophone, aligned_like('前年のデータ'))['aligned_artifact'] == 'identity_and_text_consistent'
    # Treating it as applied would have been reported as a difference.
    legacy = with_mode(artifact('前年のデータ'))
    assert check_provenance(legacy, aligned_like('前年のデータ'))['aligned_artifact'] == 'not_proven'


def test_automatic_artifact_still_reports_the_replacement_downstream():
    final = {'segments': [{'sentences': [{'text': '全年のデータ', 'words': [{'text': '全年', 'confidence': .889}]}]}]}
    homophone = with_mode(artifact('全年のデータ'), AUTOMATIC, applied=True)
    record = export(homophone, aligned=artifact('前年のデータ'), final=final)[0][0]
    assert record['applied'] and record['applied_basis'] == 'recorded'
    assert record['downstream']['status'] == 'unique_text_match'


@pytest.mark.parametrize('value', ['false', 'true', 0, 1, None, [], {}])
def test_applied_is_strict_boolean(value):
    with pytest.raises(InconsistentApplicationError, match='boolean'):
        decision_applied({'applied': value, 'accepted': True}, AUTOMATIC)


def test_explicit_null_mode_is_not_legacy():
    with pytest.raises(UnknownApplicationModeError):
        artifact_mode({'data': {'application_mode': None}})


def test_unadapted_consumers_stop_before_using_review_only():
    from jp_learning_platform.homophone_artifact_mode import require_applied_artifact
    with pytest.raises(ValueError, match='review_only'):
        require_applied_artifact({'data': {'application_mode': REVIEW_ONLY, 'decisions': []}})
    require_applied_artifact({'data': {'decisions': []}})


def test_legacy_validation_guard_still_requires_explicit_review_only_opt_in():
    from jp_learning_platform.homophone_shadow_replay import _validate_input_matches_output
    value = {'data': {'application_mode': REVIEW_ONLY, 'decisions': []}}
    calls = [lambda: _validate_input_matches_output({}, value)]
    for call in calls:
        with pytest.raises(ValueError, match='review_only'):
            call()


def test_internal_shadow_context_maps_only_applied_edits():
    from types import SimpleNamespace
    from jp_learning_platform.infrastructure.homophone_shadow_audit import _resolved_target_context
    audit = SimpleNamespace(segment_position=0, sentence_index=0, target_start=3, target_end=5, surface='資料')
    decision = {'segment_position': 0, 'sentence_index': 0, 'target_start': 0, 'target_end': 2,
                'original_text': '前年', 'selected_text': '全年分', 'accepted': True, 'applied': False}
    assert _resolved_target_context('前年の資料', '前年の資料', audit, [decision]) == ((3, 5), None)
    decision['applied'] = True
    assert _resolved_target_context('前年の資料', '全年分の資料', audit, [decision]) == ((4, 6), None)


def test_recorded_automatic_without_applied_is_unknown_not_inferred():
    with pytest.raises(InconsistentApplicationError, match='missing applied'):
        decision_applied({'accepted': True, 'original_text': '前年', 'selected_text': '全年'}, AUTOMATIC)
