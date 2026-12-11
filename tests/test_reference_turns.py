import json
from pathlib import Path
from dataclasses import replace
from jp_learning_platform.domain import Document,PipelineContext
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionStage
from experiments.replay_turn_dataset import build_stages


def test_labelled_reference_splits_both_recorded_turns_through_writers(tmp_path):
    root=Path(__file__).parents[1]
    fixture=json.loads((root/'data/language_sentence_boundaries/n2_2025_07_reference_turns.json').read_text())
    reference=(root/'input/source-text1/2025年07月N2听力.md').read_text()
    segments=tuple(_segment_from_payload(s) for s in fixture['segments'])
    words=tuple(w for g in segments for s in g.sentences for w in s.words)
    analyzer=SudachiMorphologicalAnalyzer()
    context=PipelineContext('reference-turns',Document(Path('recorded.mp3'),segments),tmp_path)
    stages=list(build_stages(analyzer,tmp_path))
    stages[0]=SentenceBoundaryResolutionStage(JapaneseSentenceBoundaryResolver(
        morphological_analyzer=analyzer,speaker_reference_text=reference))
    for stage in stages:context=stage.run(context).context
    sentences=[s for g in context.document.segments for s in g.sentences]
    assert tuple(w for s in sentences for w in s.words)==words
    texts=[c.text for c in context.document.subtitles]
    assert 'はい' in texts
    assert any(t.startswith('じゃあさっきのところだけ') for t in texts)
    assert any(t.endswith('そうしたんですが') for t in texts)
    assert any(t.startswith('健康のためには') for t in texts)
    assert not any('はい' in t and 'じゃあ' in t for t in texts)
    assert not any('そうしたんですが' in t and '健康のためには' in t for t in texts)


def test_same_speaker_labels_do_not_authorize_splitting_the_recorded_connective():
    from jp_learning_platform.workflow.sentence_boundary_stage import SentenceBoundaryResolutionRequest
    root=Path(__file__).parents[1]
    fixture=json.loads((root/'data/language_sentence_boundaries/n2_2025_07_reference_turns.json').read_text())
    segments=tuple(_segment_from_payload(s) for s in fixture['segments'][1:])
    reference='男：多い方がいいかなと思ってそうしたんですが。\n男：健康のためには少し減らしてみましょうか。'
    result=JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer(),speaker_reference_text=reference).resolve(
        SentenceBoundaryResolutionRequest(Path('recorded.mp3'),Path('/tmp'),'same-speaker-control',segments))
    assert not any(d.reason=='reference_speaker_handoff' for d in result.decisions)
    assert any('そうしたんですが健康のためには' in s.text for g in result.segments for s in g.sentences)
