"""Recorded drama boundaries: one confirmed turn and one continuation control."""
import json
from pathlib import Path

from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionRequest


CASES = {case['id']: case for case in json.loads(
    (Path(__file__).parents[1] / 'data/language_sentence_boundaries/drama_raw_segment_turn_regressions.json')
    .read_text(encoding='utf-8'))['cases']}


def resolve(case_id):
    segments = tuple(_segment_from_payload(item) for item in CASES[case_id]['segments'])
    request = SentenceBoundaryResolutionRequest(Path('drama.mp4'), Path('work'), 'drama', segments)
    return JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(request)


def test_same_speaker_continuation_remains_joined():
    result = resolve('same_speaker_continuation')
    sentences = [sentence.text for segment in result.segments for sentence in segment.sentences]
    assert len(sentences) == 1
    assert 'ご飯食べるから' in sentences[0] and '乗せてもらうと思う' in sentences[0]


def test_reference_n2_quotative_topic_continues_in_same_sentence():
    result = resolve('n2_same_speaker_topic')
    sentences = [sentence.text for segment in result.segments for sentence in segment.sentences]
    assert any('家具ってなかなかない' in text for text in sentences)


def test_reference_n2_quotative_followed_by_short_response_is_separate():
    result = resolve('n2_response_after_quotative')
    sentences = [sentence.text for segment in result.segments for sentence in segment.sentences]
    assert any('たまにはそれもいいかなって' in text for text in sentences)
    assert any(text == 'そうだね' for text in sentences)
    assert not any('いいかなってそうだね' in text for text in sentences)


def test_user_confirmed_other_speaker_reply_is_separate():
    result = resolve('drama_other_speaker_reply')
    sentences = [sentence.text for segment in result.segments for sentence in segment.sentences]
    assert not any('早く感じるようになるんだって' in text and '確かにそのくらい早い' in text
                   for text in sentences)


def test_user_confirmed_same_speaker_keeps_recorded_text():
    result = resolve('drama_same_speaker_quote')
    sentences = [sentence.text for segment in result.segments for sentence in segment.sentences]
    assert any('普通にアンサー' in text for text in sentences)


def test_user_confirmed_speaker_turn_stays_separate():
    result = resolve('user_confirmed_turn')
    sentences = [sentence.text for segment in result.segments for sentence in segment.sentences]
    assert not any('ヨーボックス' in text and 'あったよ' in text for text in sentences)


def test_repeated_predicate_evidence_does_not_capture_nominal_continuation():
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _repeated_predicate_with_final_response
    analyzer = SudachiMorphologicalAnalyzer()
    assert _repeated_predicate_with_final_response(analyzer.analyze('昨日会ったって'), analyzer.analyze('会ったよ'))
    assert not _repeated_predicate_with_final_response(analyzer.analyze('昨日会ったって'), analyzer.analyze('会った人が言ってた'))
    assert not _repeated_predicate_with_final_response(analyzer.analyze('家具って'), analyzer.analyze('なかなかないんですよね'))
    assert not _repeated_predicate_with_final_response(analyzer.analyze('昨日会った人って'), analyzer.analyze('会ったよ'))


def test_confirmed_turn_through_final_subtitle(tmp_path):
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger, LocalReadabilityOptimizer, DomainSubtitleValidator
    from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
    from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionStage
    from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationStage
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow.subtitle_merger_stage import SubtitleMergerStage
    from jp_learning_platform.workflow.readability_optimizer_stage import ReadabilityOptimizerStage
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage

    segments = tuple(_segment_from_payload(item) for item in CASES['user_confirmed_turn']['segments'])
    analyzer = SudachiMorphologicalAnalyzer()
    context = PipelineContext(run_id='drama', working_directory=tmp_path,
                              document=Document(Path('drama.mp4'), segments))
    stages = (SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)),
              WordNormalizationStage(JapaneseLearningWordNormalizer(analyzer)),
              SubtitleBuilderStage(WordSubtitleBuilder(analyzer=analyzer)),
              SubtitleDisplayNormalizationStage(), SubtitleMergerStage(ConservativeSubtitleMerger()),
              ReadabilityOptimizerStage(LocalReadabilityOptimizer()), SubtitleValidatorStage(DomainSubtitleValidator()),
              SubtitleWriterStage(ListeningJsonWriter(tmp_path)))
    for stage in stages:
        context = stage.run(context).context
    cues = [cue['text'] for cue in json.loads((tmp_path / 'drama.json').read_text())['subtitles']]
    assert any('ヨーボックス' in cue for cue in cues)
    assert any('あったよ' in cue for cue in cues)
    assert not any('ヨーボックス' in cue and 'あったよ' in cue for cue in cues)
