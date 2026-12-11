"""Recorded within-ASR-segment question and response reconstructions."""
import json
from pathlib import Path

import pytest

from jp_learning_platform.domain import Document, PipelineContext
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver, _independent_polite_question_restart
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer, JapaneseLearningWordNormalizer
from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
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

CASES = json.loads((Path(__file__).parents[1] / 'data/language_sentence_boundaries/n2_internal_question_turn_regressions.json').read_text())['cases']


@pytest.mark.parametrize(('left', 'right'), [
    ('何をするか', '教えてください'),
    ('どこですか', '教えてください'),
    ('誰が来ますか', 'という質問に答えてください'),
    ('人はいないか', 'って話が来たんです'),
])
def test_embedded_question_is_not_an_independent_restart(left, right):
    analyzer = SudachiMorphologicalAnalyzer()
    assert not _independent_polite_question_restart(left, right, analyzer.analyze(left), analyzer.analyze(right))


@pytest.mark.parametrize(('case', 'question', 'response'), [
    (CASES[0], 'サッカーですか', '最近は友人が'),
    (CASES[1], 'どのくらいの年齢の方が多いんですか', '思ったより'),
], ids=['2021', '2025'])
def test_question_and_response_stay_separate_through_subtitles(case, question, response, tmp_path):
    analyzer = SudachiMorphologicalAnalyzer()
    segments = tuple(_segment_from_payload(segment) for segment in case['segments'])
    context = PipelineContext('test', Document(Path('audio.mp3'), segments), tmp_path)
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
    sentences = [sentence['text'] for seg in payload['segments'] for sentence in seg['sentences']]
    cues = [cue['text'] for cue in payload['subtitles']]
    assert any(question in text for text in sentences)
    assert any(response in text for text in sentences)
    assert not any(question in text and response in text for text in sentences)
    assert not any(question in text and response in text for text in cues)
    assert ''.join(w.text for seg in segments for s in seg.sentences for w in s.words) == ''.join(
        w.text for seg in context.document.segments for s in seg.sentences for w in s.words)
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    blocks = (tmp_path / 'audio.srt').read_text().split('\n\n')
    assert not any(question in block and response in block for block in blocks)


JULY_2014_CASES = json.loads(
    (Path(__file__).parents[1] / "data/language_sentence_boundaries/n2_2014_07_utterance_boundaries.json")
    .read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize("case", JULY_2014_CASES, ids=lambda case: case["id"])
def test_july_2014_utterance_boundaries_through_subtitles(case, tmp_path):
    analyzer = SudachiMorphologicalAnalyzer()
    segments = tuple(_segment_from_payload(segment) for segment in case["segments"])
    context = PipelineContext("test", Document(Path("audio.mp3"), segments), tmp_path)
    stages = (
        SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(morphological_analyzer=analyzer)),
        WordNormalizationStage(JapaneseLearningWordNormalizer(analyzer)),
        SubtitleBuilderStage(WordSubtitleBuilder(analyzer=analyzer)),
        SubtitleDisplayNormalizationStage(),
        SubtitleMergerStage(ConservativeSubtitleMerger()),
        ReadabilityOptimizerStage(LocalReadabilityOptimizer()),
        SubtitleValidatorStage(DomainSubtitleValidator()),
        SubtitleWriterStage(ListeningJsonWriter(tmp_path)),
    )
    for stage in stages:
        context = stage.run(context).context

    payload = json.loads((tmp_path / "audio.json").read_text(encoding="utf-8"))
    cues = [cue["text"] for cue in payload["subtitles"]]
    left, right = case["left"], case["right"]
    assert any(left in cue for cue in cues)
    assert any(right in cue for cue in cues)
    if case["id"] == "past_attributive":
        assert any(left + right in cue for cue in cues)
    else:
        assert not any(left in cue and right in cue for cue in cues)


@pytest.mark.parametrize(("left", "right"), [
    ("書類を確認してくれる", "貸し出し中の資料を確認してくれる人を探しています"),
    ("転職したんだって", "言ってたよ"),
    ("届かなかった", "うんと高い棚に置いてあった"),
])
def test_unmarked_restart_keeps_dependent_continuations(left, right):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _unmarked_utterance_restart

    assert _unmarked_utterance_restart(left, right, SudachiMorphologicalAnalyzer(), True) is None
