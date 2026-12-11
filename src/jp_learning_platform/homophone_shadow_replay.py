"""Replay bounded homophone shadow evidence using saved stage artifacts."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from jp_learning_platform.infrastructure.analysis_environment import ginza_environment_identity, sudachi_environment_identity
from jp_learning_platform.infrastructure.homophone_shadow_audit import run_shadow_audit, expand_rejected_decision_targets, expand_compound_noun_targets
from jp_learning_platform.infrastructure.pipeline_cache import _context_from_payload
from jp_learning_platform.workflow.homophone_stage import HomophoneCandidateGenerationAudit


def _validate_input_matches_output(source, stage, *, allow_review_only=False):
    """Reject a different upstream state, including changed context outside the target.

    By default a review-only artifact is refused, because these callers read
    ``accepted`` as an applied edit. With ``allow_review_only`` the output text
    is rebuilt from the decisions that were *actually applied* (as interpreted by
    ``homophone_artifact_mode``): a review-only run applied none, so its output
    text must equal its input. An unknown or inconsistent application state is
    an error, never a guess.
    """
    from jp_learning_platform.homophone_artifact_mode import (
        artifact_mode, decision_applied, require_applied_artifact)
    if allow_review_only:
        mode, _ = artifact_mode(stage)

        def changes_text(decision):
            return decision_applied(decision, mode)[0]
    else:
        require_applied_artifact(stage)

        def changes_text(decision):
            return decision['accepted']
    inputs = {segment['position']: segment for segment in source['context']['document']['segments']}
    outputs = {segment['position']: segment for segment in stage['context']['document']['segments']}
    if inputs.keys() != outputs.keys():
        raise ValueError('Input and output segment positions differ')
    from jp_learning_platform.homophone_artifact_mode import artifact_application_view
    # Validate every decision, including decisions not matched to a sentence.
    normalized, _ = artifact_application_view(stage)
    decisions = normalized if allow_review_only else stage['data']['decisions']
    for position, segment in inputs.items():
        sentences = segment['sentences']
        output_sentences = outputs[position]['sentences']
        if len(sentences) != len(output_sentences):
            raise ValueError(f'Sentence counts differ at segment {position}')
        for index, sentence in enumerate(sentences):
            original = sentence['text']
            rebuilt = original
            changes = sorted((d for d in decisions if d['segment_position'] == position
                              and d['sentence_index'] == index and changes_text(d)),
                             key=lambda d: d['target_start'], reverse=True)
            previous_start = len(original)
            for change in changes:
                start, end = change['target_start'], change['target_end']
                if start is None or end is None or not (0 <= start < end <= previous_start) or original[start:end] != change['original_text']:
                    raise ValueError(f'Invalid or overlapping decision at segment {position}, sentence {index}')
                rebuilt = rebuilt[:start] + change['selected_text'] + rebuilt[end:]
                previous_start = start
            if rebuilt != output_sentences[index]['text']:
                raise ValueError(f'Input is not the homophone stage input at segment {position}, sentence {index}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input_artifact', type=Path, help='Actual input to the homophone stage, e.g. 02_align.json')
    parser.add_argument('homophone_artifact', type=Path, help='Saved 04_homophone_resolution.json from the same run')
    parser.add_argument('--output', type=Path, required=True, help='New JSON report; existing files are not overwritten')
    parser.add_argument('--segment', type=int, action='append', default=[])
    parser.add_argument('--sentence', type=int)
    parser.add_argument('--offset', type=int, help='Zero-based Unicode code-point offset within the input sentence')
    parser.add_argument('--surface', help='Exact original target surface')
    parser.add_argument('--include-rejected-decisions', action='store_true',
                        help='Also select rejected inflected formal decisions')
    parser.add_argument('--include-compound-nouns', action='store_true',
                        help='Also select dictionary-decomposable nominal compounds')
    parser.add_argument('--limit', type=int, default=1)
    parser.add_argument('--candidates', type=int, default=8)
    parser.add_argument('--model-calls', type=int, default=80)
    parser.add_argument('--target-model-calls', type=int, default=None,
                        help='Per-target score budget (default: estimated 1+N*(1+2K), capped by --model-calls)')
    parser.add_argument('--model-id', default='tohoku-nlp/bert-base-japanese-v3')
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--top-k', type=int, default=80)
    args = parser.parse_args(argv)
    if args.limit < 1 or args.candidates < 1 or args.model_calls < 1 or (args.target_model_calls is not None and args.target_model_calls < 1) or args.top_k < 1:
        parser.error('Limits must be positive')
    if any(x < 0 for x in args.segment) or (args.sentence is not None and args.sentence < 0) or (args.offset is not None and args.offset < 0):
        parser.error('Segment, sentence, and offset must be non-negative')
    if (args.offset is not None or args.sentence is not None) and len(args.segment) != 1:
        parser.error('Sentence or offset requires exactly one segment')
    if args.surface == '' or (not args.segment and args.offset is None and args.surface is None):
        parser.error('Supply a nonempty segment or target selector')
    if args.output.exists():
        parser.error('Output already exists; choose a new report path')
    source_bytes = args.input_artifact.read_bytes()
    stage_bytes = args.homophone_artifact.read_bytes()
    source, stage = json.loads(source_bytes), json.loads(stage_bytes)
    if source.get('run_name') != stage.get('run_name') or source.get('source_path') != stage.get('source_path'):
        parser.error('Artifacts must come from the same run and source')
    if stage.get('stage') != 'homophone-resolution' or stage.get('status') != 'succeeded' or source.get('status') != 'succeeded':
        parser.error('Expected successful input and homophone-resolution stage artifacts')
    if source.get('stage') not in {'whisper', 'reviewed-transcript-corrections', 'whisperx-alignment', 'qwen-repair'}:
        parser.error('Input must be the stage immediately before homophone resolution')
    try:
        _validate_input_matches_output(source, stage, allow_review_only=True)
    except ValueError as error:
        parser.error(str(error))
    from jp_learning_platform.homophone_artifact_mode import artifact_application_view
    resolved_decisions, application = artifact_application_view(stage)
    segments = _context_from_payload(source['context']).document.segments
    resolved_segments = _context_from_payload(stage['context']).document.segments
    audits = tuple(HomophoneCandidateGenerationAudit(**item) for item in stage['data']['candidate_generation_audits'])
    selection_diagnostics = None
    compound_diagnostics = None
    try:
        if args.include_rejected_decisions:
            from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer
            audits, selection_diagnostics = expand_rejected_decision_targets(
                segments, audits, stage['data']['decisions'], SudachiReadingAnalyzer())
        if args.include_compound_nouns:
            from jp_learning_platform.infrastructure.homophone_resolver import SudachiReadingAnalyzer
            audits, compound_diagnostics = expand_compound_noun_targets(segments, audits, SudachiReadingAnalyzer())
        report = run_shadow_audit(segments, audits, model_id=args.model_id, device=args.device,
                                  top_k=args.top_k, limit=args.limit, positions=tuple(args.segment),
                                  candidate_limit=args.candidates, model_call_limit=args.model_calls,
                                  target_model_call_limit=args.target_model_calls,
                                  sentence_index=args.sentence, target_offset=args.offset, target_surface=args.surface,
                                  resolved_segments=resolved_segments, decisions=resolved_decisions)
    except ValueError as error:
        parser.error(str(error))
    report.update(application)
    report['evaluation_basis'] = 'shadow evidence on saved input and actually applied output; not automatic application'
    report['target_selection'] = {'include_rejected_decisions': args.include_rejected_decisions,
                                  'rejected_decision_diagnostics': selection_diagnostics,
                                  'include_compound_nouns': args.include_compound_nouns,
                                  'compound_noun_diagnostics': compound_diagnostics}
    report['provenance'] = {'run_name': source['run_name'], 'source_path': source['source_path'],
                            'input_artifact': str(args.input_artifact), 'input_sha256': sha256(source_bytes).hexdigest(),
                            'homophone_artifact': str(args.homophone_artifact), 'homophone_sha256': sha256(stage_bytes).hexdigest(),
                            'sudachi_environment': sudachi_environment_identity(), 'ginza_environment': ginza_environment_identity()}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as destination:
        json.dump(report, destination, ensure_ascii=False, indent=2)
        destination.write('\n')
    print(f"Wrote {args.output}; selected {report['selected_targets']} target(s), {report['model_calls']} score calls")
    return 0


if __name__ == '__main__':
    sys.exit(main())
