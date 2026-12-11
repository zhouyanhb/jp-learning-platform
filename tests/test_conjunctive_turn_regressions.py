"""Recorded turn boundaries and same-speaker continuation controls."""
import json
from pathlib import Path

import pytest

pytest.importorskip('sudachipy')  # these cases need the real morphological analyzer

from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionRequest


CASES = {case['id']: case for case in json.loads(
    (Path(__file__).parents[1] / 'data/language_sentence_boundaries/conjunctive_turn_regressions.json')
    .read_text(encoding='utf-8'))['cases']}
CASES['n2_2021_turn_and_following_context'] = json.loads(
    (Path(__file__).parents[1] / 'data/language_sentence_boundaries/n2_2021_turn_and_continuation.json')
    .read_text(encoding='utf-8'))


def resolve(case_id):
    segments = tuple(_segment_from_payload(item) for item in CASES[case_id]['segments'])
    result = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
        SentenceBoundaryResolutionRequest(Path('n2.mp3'), Path('work'), 'regression', segments))
    return [sentence.text for segment in result.segments for sentence in segment.sentences]


@pytest.mark.parametrize(('case_id', 'left', 'right'), [
    ('n2_2021_phone_continuation', '山田さんから電話があって', '次のレッスンから'),
    ('n2_2021_deictic_continuation', '話をするようになって', 'それが結構楽しくて'),
])
def test_reference_same_speaker_continuation_stays_together(case_id, left, right):
    assert any(left in text and right in text for text in resolve(case_id))


@pytest.mark.parametrize(('left', 'right'), [
    ('本を読んで', 'それが面白くて続きも読みました'),
    ('図書館に行って', 'この間借りた本を返しました'),
    ('会議があるんだって', '聞きました'),
])
def test_pause_alone_does_not_reject_dependent_continuations(left, right):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
        _has_cross_segment_speaker_turn_veto,
    )
    analyzer = SudachiMorphologicalAnalyzer()
    assert not _has_cross_segment_speaker_turn_veto(
        left, right, analyzer.analyze(left), analyzer.analyze(right), 0.64)


class KnownSpeakerTurnMerged(Exception):
    """The expected boundaries still contain both reference-labelled turns."""


def assert_reference_turn_separated(case_id, left, right):
    sentences = resolve(case_id)
    if any(left in text and right in text for text in sentences):
        raise KnownSpeakerTurnMerged(case_id)
    assert any(left in text for text in sentences), 'Missing left reference text'
    assert any(right in text for text in sentences), 'Missing right reference text'


@pytest.mark.parametrize(('case_id', 'left', 'right'), [
    ('n2_2021_speaker_change', '捨てるのもったいなくて', 'この間大学の掲示板'),
    ('n2_2025_speaker_change', 'ポスターを掲示してもらって', 'それもいいですが'),
])
def test_reference_different_speakers_stay_separate(case_id, left, right):
    assert_reference_turn_separated(case_id, left, right)


@pytest.mark.parametrize(('case_id', 'left', 'right'), [
    ('n2_2021_speaker_change', '捨てるのもったいなくて', 'この間大学の掲示板'),
    ('n2_2025_speaker_change', 'ポスターを掲示してもらって', 'それもいいですが'),
    ('n2_2021_turn_and_following_context', '捨てるのもったいなくて', 'この間大学の掲示板'),
])
def test_reference_turns_stay_separate_through_json_and_subtitles(case_id, left, right, tmp_path):
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.srt_subtitle_writer import SrtSubtitleWriter
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger, DomainSubtitleValidator, LocalReadabilityOptimizer
    from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
    from jp_learning_platform.workflow.readability_optimizer_stage import ReadabilityOptimizerStage
    from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionStage
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow.subtitle_merger_stage import SubtitleMergerStage
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationStage

    analyzer = SudachiMorphologicalAnalyzer()
    segments = tuple(_segment_from_payload(item) for item in CASES[case_id]['segments'])
    context = PipelineContext(run_id='test', working_directory=tmp_path, document=Document(Path('audio.mp3'), segments))
    stages = (
        SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)),
        WordNormalizationStage(JapaneseLearningWordNormalizer(analyzer)),
        SubtitleBuilderStage(WordSubtitleBuilder(analyzer=analyzer)),
        SubtitleDisplayNormalizationStage(), SubtitleMergerStage(ConservativeSubtitleMerger()),
        ReadabilityOptimizerStage(LocalReadabilityOptimizer()), SubtitleValidatorStage(DomainSubtitleValidator()),
        SubtitleWriterStage(ListeningJsonWriter(tmp_path)),
    )
    for stage in stages:
        context = stage.run(context).context
    payload = json.loads((tmp_path / 'audio.json').read_text())
    subtitles = [cue['text'] for cue in payload['subtitles']]
    assert any(left in cue for cue in subtitles)
    assert any(right in cue for cue in subtitles)
    assert not any(left in cue and right in cue for cue in subtitles)
    if case_id == 'n2_2021_turn_and_following_context':
        assert any(cue.startswith('連絡すれば') for cue in subtitles)
        assert not any(cue.endswith(('活動を', '活動をしている')) for cue in subtitles)
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    blocks = (tmp_path / 'audio.srt').read_text().strip().split('\n\n')
    assert any(left in block for block in blocks)
    assert any(right in block for block in blocks)
    assert not any(left in block and right in block for block in blocks)


def test_unrelated_assertion_does_not_become_known_merge(monkeypatch):
    def broken_resolver(_case_id):
        raise AssertionError('unrelated resolver failure')
    monkeypatch.setattr(__import__(__name__, fromlist=['resolve']), 'resolve', broken_resolver)
    with pytest.raises(AssertionError, match='unrelated resolver failure'):
        assert_reference_turn_separated('unused', 'left', 'right')
