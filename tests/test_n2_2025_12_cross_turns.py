import json
import unicodedata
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

CASES = json.loads((Path(__file__).parents[1] / 'data/language_sentence_boundaries/n2_2025_12_cross_turn_regressions.json').read_text())['cases']


@pytest.mark.parametrize('case', CASES, ids=lambda x: x['name'])
def test_question_and_response_stay_separate_through_subtitles(case, tmp_path):
    question, response = case['left'], case['right']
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
    def lexical(text):
        return ''.join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith('P'))
    assert lexical(''.join(w.text for seg in segments for s in seg.sentences for w in s.words)) == lexical(''.join(
        w.text for seg in context.document.segments for s in seg.sentences for w in s.words))
    SubtitleWriterStage(SrtSubtitleWriter(tmp_path)).run(context)
    blocks = (tmp_path / 'audio.srt').read_text().split('\n\n')
    assert not any(question in block and response in block for block in blocks)

@pytest.mark.parametrize(('left','right'), [
    ('はい', 'それでお願いします'),
    ('はい', 'ぜひやりたいです'),
    ('うん', '案を作ってくれたらみんなで確認するから'),
    ('完成したので', 'ではなく、続けて確認します'),
])
def test_acknowledgement_and_embedded_continuation_are_not_forced_apart(left, right):
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _conversation_restart_boundary
    assert not _conversation_restart_boundary(left, right, SudachiMorphologicalAnalyzer())
