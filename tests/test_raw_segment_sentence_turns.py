"""Recorded aligned segments exercise reconstruction before any sentence repair."""
import json
from pathlib import Path
import pytest
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionRequest

CASES=json.loads((Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_raw_segment_turn_regressions.json').read_text())['cases']

@pytest.mark.parametrize('case',CASES,ids=lambda c:c['id'])
def test_reconstruction_on_original_aligned_segments(case):
    original=tuple(_segment_from_payload(x) for x in case['segments'])
    request=SentenceBoundaryResolutionRequest(Path('test.mp3'),Path('work'),'raw',original)
    result=JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(request)
    sentences=[s for seg in result.segments for s in seg.sentences]
    words_before=[w for seg in original for s in seg.sentences for w in s.words]
    words_after=[w for s in sentences for w in s.words]
    if case['id']=='connected_causal_particle':
        import unicodedata
        def content(word):
            return (''.join(c for c in word.text if not unicodedata.category(c).startswith('P')),
                    word.time_range, word.confidence)
        assert [content(w) for w in words_before]==[content(w) for w in words_after]
    else:
        assert words_before==words_after
    if case['id']=='same_speaker_question':
        question=[s for s in sentences if '練習休みがち' in s.text]
        assert len(question)==1 and 'どうしたの' in question[0].text and question[0].is_question
        assert all(not ('どうしたの' in s.text and '試合が近い' in s.text) for s in sentences)
    elif case['id']=='connected_causal_particle':
        containing=[s for s in sentences if '風が強かった' in s.text]
        assert len(containing)==1 and '風が強かったのでスピード' in containing[0].text
        assert not any(s.text.startswith('でスピード') for s in sentences)
    else:
        previous=[s for s in sentences if '今のスタッフの人数' in s.text]
        following=[s for s in sentences if 'やっぱり席を増やす' in s.text]
        assert len(previous)==len(following)==1
        assert previous[0] is not following[0]


@pytest.mark.parametrize('case',CASES[:2],ids=lambda c:c['id'])
def test_raw_aligned_segments_through_final_json(case,tmp_path):
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
    from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger,LocalReadabilityOptimizer,DomainSubtitleValidator
    from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionStage
    from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationStage
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow.subtitle_merger_stage import SubtitleMergerStage
    from jp_learning_platform.workflow.readability_optimizer_stage import ReadabilityOptimizerStage
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    segs=tuple(_segment_from_payload(x) for x in case['segments']);an=SudachiMorphologicalAnalyzer()
    ctx=PipelineContext(run_id='raw',working_directory=tmp_path,document=Document(Path('test.mp3'),segs))
    stages=(SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(morphological_analyzer=an)),
            WordNormalizationStage(JapaneseLearningWordNormalizer(an)),SubtitleBuilderStage(WordSubtitleBuilder(analyzer=an)),
            SubtitleDisplayNormalizationStage(),SubtitleMergerStage(ConservativeSubtitleMerger()),
            ReadabilityOptimizerStage(LocalReadabilityOptimizer()),SubtitleValidatorStage(DomainSubtitleValidator()),
            SubtitleWriterStage(ListeningJsonWriter(tmp_path)))
    for stage in stages:ctx=stage.run(ctx).context
    payload=json.loads((tmp_path/'test.json').read_text())
    assert payload['schema_version']=='1.8'
    cues=[s['text'] for s in payload['subtitles']]
    if case['id']=='same_speaker_question':
        assert any('練習休みがちだけどどうしたの' in text for text in cues)
    else:
        assert not any('今のスタッフの人数' in t and 'やっぱり席を増やす' in t for t in cues)
        assert any('今のスタッフの人数' in t for t in cues)
        assert any('やっぱり席を増やす' in t for t in cues)
