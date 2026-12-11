"""Exercise sentence reconstruction with the original aligned segments."""
import json
from pathlib import Path

import pytest

from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionRequest


CASES = json.loads((Path(__file__).parents[1] / 'data/language_sentence_boundaries/n2_2025_07_reconstruction_regressions.json').read_text())['cases']


def test_prefixed_nominal_dependency_does_not_merge_a_negative_predicate():
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _forms_contextual_adnominal_dependency

    analyzer = SudachiMorphologicalAnalyzer()
    assert _forms_contextual_adnominal_dependency('昔懐かしい', 'お菓子が並んでいます', analyzer)
    assert not _forms_contextual_adnominal_dependency('買いに行く時間がない', 'お茶を飲みながら買い物ができる', analyzer)


def test_existing_extended_word_boundary_keeps_its_previous_end_time():
    fixture = json.loads((Path(__file__).parents[1] / 'data/language_sentence_boundaries/n2_2024_12_tail_boundary_regression.json').read_text())
    segments = tuple(_segment_from_payload(segment) for segment in fixture['segments'])
    result = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
        SentenceBoundaryResolutionRequest(Path('audio.mp3'), Path('work'), 'test', segments))
    sentence = next(s for segment in result.segments for s in segment.sentences if '大人でも十分に楽しめる' in s.text)
    assert sentence.time_range.end_seconds == pytest.approx(1494.324)
    assert sentence.words[-1].time_range.end_seconds == pytest.approx(1494.324)


@pytest.mark.parametrize(('left', 'right', 'pause', 'asr_boundary'), [
    ('返信が来るそうですから', '連絡してください', 0.72, True),
    ('時間がありませんから', '早めに出発してください', 0.72, True),
    ('同じ部屋ですから', 'じゃあお願いします', 0.0, False),
])
def test_causal_continuations_are_not_split_without_combined_restart_evidence(left, right, pause, asr_boundary):
    from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _split_discourse_restarts

    words = []
    for index, char in enumerate(left + right):
        start = index * .1 + (pause if index >= len(left) else 0.)
        words.append(Word(char, TimeRange(start, start + .1)))
    sentence = Sentence(left + right, TimeRange(0., words[-1].time_range.end_seconds),
                        words=tuple(words), asr_boundary_word_indexes=(len(left),) if asr_boundary else ())
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))
    result, _ = _split_discourse_restarts((segment,), SudachiMorphologicalAnalyzer())
    assert [s.text for s in result[0].sentences] == [left + right]


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['id'])
def test_recorded_aligned_segments_reconstruct_complete_sentences(case):
    original = tuple(_segment_from_payload(segment) for segment in case['segments'])
    resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer())
    result = resolver.resolve(SentenceBoundaryResolutionRequest(Path('audio.mp3'), Path('work'), 'test', original))
    sentences = [sentence for segment in result.segments for sentence in segment.sentences]
    text = [''.join(sentence.text.split()) for sentence in sentences]
    if case['id'] == 'adnominal_nominal_prefix':
        assert any('昔懐かしいお菓子がたくさん並んでいます' in sentence for sentence in text)
        assert not any(sentence.endswith('昔懐かしい') for sentence in text)
    elif case['id'] == 'independent_announcements':
        assert any(sentence == 'これからテントの片付けを行います' for sentence in text)
        assert any(sentence == '安全の観点から作業の前に作業用手袋をするのを忘れないでください' for sentence in text)
        assert any(sentence == '受付の机と椅子については畳んだテントと一緒にトラックに積み込んでください' for sentence in text)
    else:
        assert 'あ私凛さんに伝えておきます' in text
        assert '同じ量ですから' in text
        assert 'じゃあお願いします' in text
    before = [word for segment in original for sentence in segment.sentences for word in sentence.words]
    after = [word for sentence in sentences for word in sentence.words]
    assert [w.text for w in before] == [w.text for w in after]
    # The existing resolver can repair an unrelated stretched word after the
    # announcement. The reconstruction examples themselves keep their times.
    if case['id'] == 'independent_announcements':
        before = [w for w in before if 439 <= w.time_range.start_seconds < 453.2]
        after = [w for w in after if 439 <= w.time_range.start_seconds < 453.2]
    elif case['id'] == 'causal_discourse_restart':
        before = [w for w in before if 138.4 <= w.time_range.start_seconds < 144.09]
        after = [w for w in after if 138.4 <= w.time_range.start_seconds < 144.09]
    assert [(w.text, w.time_range, w.confidence) for w in before] == [(w.text, w.time_range, w.confidence) for w in after]


@pytest.mark.parametrize('case', CASES, ids=lambda case: case['id'])
def test_reconstructed_sentences_survive_subtitle_stages(case, tmp_path):
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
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
    segments = tuple(_segment_from_payload(segment) for segment in case['segments'])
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
    sentences = [s for seg in payload['segments'] for s in seg['sentences']]
    if case['id'] == 'adnominal_nominal_prefix':
        assert any('昔懐かしいお菓子がたくさん並んでいます' in ''.join(s['text'].split()) for s in sentences)
    elif case['id'] == 'independent_announcements':
        assert any(''.join(s['text'].split()) == 'これからテントの片付けを行います' for s in sentences)
        assert any(''.join(s['text'].split()) == '安全の観点から作業の前に作業用手袋をするのを忘れないでください' for s in sentences)
        assert any(''.join(s['text'].split()) == '受付の机と椅子については畳んだテントと一緒にトラックに積み込んでください' for s in sentences)
    else:
        normalized = [''.join(s['text'].split()) for s in sentences]
        assert 'あ私凛さんに伝えておきます' in normalized
        assert '同じ量ですから' in normalized
        assert 'じゃあお願いします' in normalized
        cues = [c['text'] for c in payload['subtitles']]
        assert not any('同じ量ですから' in cue and 'じゃあお願いします' in cue for cue in cues)
    # Validation above verifies source ranges after display normalization and merging.
