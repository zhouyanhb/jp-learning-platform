"""Output helpers must invalidate the builder without invalidating its prefix."""
import ast
import inspect

import pytest

from jp_learning_platform.infrastructure import japanese_display_syntax as syntax
from jp_learning_platform.infrastructure import short_response_timing as audio
from jp_learning_platform.infrastructure import word_subtitle_builder as builder


def test_declared_helpers_cover_the_current_local_output_call_graph():
    """Catch a future call to a new local helper omitted from the declaration."""
    tree = ast.parse(inspect.getsource(builder))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'WordSubtitleBuilder')
    roots = [node for node in cls.body if isinstance(node, ast.FunctionDef)
             and node.name != 'cache_fingerprint_identity']

    def calls(node):
        return {item.func.id for item in ast.walk(node)
                if isinstance(item, ast.Call) and isinstance(item.func, ast.Name)}

    pending = set().union(*(calls(node) for node in roots))
    seen = set()
    while pending - seen:
        name = next(iter(pending - seen))
        seen.add(name)
        if name in functions:
            pending.update(calls(functions[name]))
    assert set(builder._DISPLAY_HELPER_NAMES) == seen.intersection(functions)
    assert '_furthest_display_boundary' not in builder._DISPLAY_HELPER_NAMES
    assert '_raw_offsets' not in builder._DISPLAY_HELPER_NAMES


@pytest.mark.parametrize('name', builder._DISPLAY_HELPER_NAMES)
def test_each_reachable_local_helper_source_changes_the_fingerprint(monkeypatch, name):
    instance = builder.WordSubtitleBuilder()
    original = instance.cache_fingerprint_identity()
    target = getattr(builder, name)
    getsource = inspect.getsource

    def changed_source(obj):
        source = getsource(obj)
        return source + '\n# changed implementation\n' if obj is target else source

    monkeypatch.setattr(builder.inspect, 'getsource', changed_source)
    assert instance.cache_fingerprint_identity() != original


@pytest.mark.parametrize('target', [
    syntax.dependency_boundary_score, syntax.enumeration_boundaries,
    syntax.GinzaDisplaySyntaxAnalyzer, syntax._pipeline,
    builder.SudachiMorphologicalAnalyzer, audio.detect_short_response_end,
    audio.decode_audio_window, audio.quiet_tail_end,
])
def test_parser_and_short_response_dependencies_are_visible(monkeypatch, target):
    instance = builder.WordSubtitleBuilder()
    original = instance.cache_fingerprint_identity()
    getsource = inspect.getsource

    def changed_source(obj):
        source = getsource(obj)
        return source + '\n# changed external helper\n' if obj is target else source

    monkeypatch.setattr(builder.inspect, 'getsource', changed_source)
    assert instance.cache_fingerprint_identity() != original


def test_unused_legacy_helpers_do_not_invalidate_the_cache(monkeypatch):
    instance = builder.WordSubtitleBuilder()
    original = instance.cache_fingerprint_identity()
    getsource = inspect.getsource

    def changed_source(obj):
        source = getsource(obj)
        return source + '\n# inactive code change\n' if obj in (
            builder._furthest_display_boundary, builder._raw_offsets) else source

    monkeypatch.setattr(builder.inspect, 'getsource', changed_source)
    assert instance.cache_fingerprint_identity() == original


def test_fingerprinting_does_not_construct_analyzers_or_decode_audio(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError('fingerprinting must not run analysis or audio detection')

    class UnconstructedAnalyzer:
        def __init__(self):
            unexpected()

    monkeypatch.setattr(builder, 'SudachiMorphologicalAnalyzer', UnconstructedAnalyzer)
    monkeypatch.setattr(syntax, '_pipeline', unexpected)
    monkeypatch.setattr(audio.subprocess, 'run', unexpected)
    first = builder.WordSubtitleBuilder().cache_fingerprint_identity()
    assert builder.WordSubtitleBuilder().cache_fingerprint_identity() == first


def test_shared_audio_helper_also_invalidates_its_earlier_consumer(monkeypatch):
    from jp_learning_platform.infrastructure.alignment_tail_repairer import AudioAlignmentTailRepairer
    from jp_learning_platform.workflow.alignment_tail_stage import AlignmentTailRepairStage
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_pipeline_runner import _cumulative_stage_fingerprints
    from jp_learning_platform.workflow.whisper_stage import WhisperStage

    class UnusedTranscriber:
        def transcribe(self, request):
            raise AssertionError('fingerprint-only test must not transcribe')

    stages = (WhisperStage(UnusedTranscriber()),
              AlignmentTailRepairStage(AudioAlignmentTailRepairer()),
              SubtitleBuilderStage(builder.WordSubtitleBuilder()))
    before = _cumulative_stage_fingerprints('shared-dependency', stages, audio_normalizer=None)
    getsource = inspect.getsource

    def changed_source(obj):
        source = getsource(obj)
        return source + '\n# updated quiet-tail logic\n' if obj is audio.quiet_tail_end else source

    monkeypatch.setattr(builder.inspect, 'getsource', changed_source)
    after = _cumulative_stage_fingerprints('shared-dependency', stages, audio_normalizer=None)
    assert before[0] == after[0]
    assert before[1] != after[1]  # Its existing tail-repair fingerprint also sees this dependency.
    assert before[2] != after[2]


def test_explicit_default_parser_instance_still_declares_its_pipeline(monkeypatch):
    instance = builder.WordSubtitleBuilder(syntax_analyzer=syntax.GinzaDisplaySyntaxAnalyzer())
    before = instance.cache_fingerprint_identity()
    getsource = inspect.getsource
    target = syntax._pipeline

    def changed_source(obj):
        source = getsource(obj)
        return source + '\n# changed parser loader\n' if obj is target else source

    monkeypatch.setattr(builder.inspect, 'getsource', changed_source)
    assert instance.cache_fingerprint_identity() != before
