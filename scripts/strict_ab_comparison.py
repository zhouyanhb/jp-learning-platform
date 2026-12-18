#!/usr/bin/env python3
"""
Round 34C-Fix1: Strict A/B comparison for copular_onset dependency protection fix.

A = original resolver (HEAD, git blob 25c87eed): `if conjunction or deictic_onset:`
B = current resolver: `if conjunction or copular_onset or deictic_onset:`

Both run the full resolve() pipeline on identical 04d inputs.
No archived 05 files are used — both A and B are freshly computed.
"""
import importlib
import json
import shutil
import sys
import tempfile
from pathlib import Path
from dataclasses import dataclass, field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import (
    JapaneseSentenceBoundaryResolver,
    SudachiMorphologicalAnalyzer,
)
from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import (
    _contextual_discourse_restart as _ctx_discourse_B,
)
from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer

# ---------------------------------------------------------------------------
# Define version A (original) directly — the only difference is line 5936:
# A: if conjunction or deictic_onset:
# B: if conjunction or copular_onset or deictic_onset:
# ---------------------------------------------------------------------------
import jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver as _resolver_mod

_fn_B = _resolver_mod._contextual_discourse_restart

def _fn_A(left_text, right_text, left, right):
    """Version A: original resolver without copular_onset in joint dep gate."""
    if not left or len(right) < 3 or not _resolver_mod._is_complete_clause(right):
        return False
    if any(left_text.count(a) > left_text.count(b) for a, b in (("「", "」"), ("『", "』"))):
        return False
    complete = _resolver_mod._is_complete_clause(left)
    elliptical = (left[-1].part_of_speech[:2] == ("助詞", "接続助詞")
                  and any(m.part_of_speech[0] in {"動詞", "形容詞"} for m in left[:-1]))
    if not (complete or elliptical):
        return False
    first = right[0].part_of_speech[0]
    conjunction = first == "接続詞"
    copular_onset = (first == "助動詞" and right[0].conjugation_type == "助動詞-ダ"
                     and right[1].part_of_speech[:2] == ("助詞", "接続助詞"))
    deictic_onset = first == "代名詞" and right[1].part_of_speech[:2] == ("助詞", "格助詞")
    if not (conjunction or copular_onset or deictic_onset):
        return False
    # DIFFERENCE: original does NOT include copular_onset here
    if conjunction or deictic_onset:
        full = _resolver_mod._sentence_dependencies(left_text + right_text)
        onset = next((t for t in full if t.start == len(left_text)), None)
        if deictic_onset and onset is not None and onset.relation in {"obl", "obj", "nsubj"}:
            return False
        if onset is None or (onset.relation in {"mark", "aux", "case", "fixed"}
                             and onset.head_start < len(left_text)):
            return False
    tokens = _resolver_mod._sentence_dependencies(right_text)
    if not tokens or tokens[0].relation not in {"cc", "discourse", "dep"}:
        return False
    return any(t.relation == "ROOT" and t.start >= len(right[0].surface) + len(right[1].surface)
               for t in tokens)

assert _fn_A is not _fn_B, "A and B must be different functions"


def run_resolve_with_fn(segments, fn_override, label):
    """Run resolve() with a specific _contextual_discourse_restart implementation."""
    # Monkey-patch
    original = _resolver_mod._contextual_discourse_restart
    _resolver_mod._contextual_discourse_restart = fn_override
    try:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id=label,
            segments=tuple(segments),
        )
        resolver = JapaneseSentenceBoundaryResolver(
            morphological_analyzer=SudachiMorphologicalAnalyzer(),
        )
        result = resolver.resolve(request)

        sentences = []
        for seg in result.segments:
            for sent in seg.sentences:
                sentences.append({
                    'text': sent.text,
                    'time_range': {
                        'start': sent.time_range.start_seconds,
                        'end': sent.time_range.end_seconds,
                    },
                    'words': [
                        {
                            'text': w.text,
                            'time_range': {
                                'start': w.time_range.start_seconds,
                                'end': w.time_range.end_seconds,
                            },
                        }
                        for w in sent.words
                    ],
                })

        decisions = []
        for dec in result.decisions:
            decisions.append({
                'segment_position': dec.segment_position,
                'sentence_index': dec.sentence_index,
                'word_index': dec.word_index,
                'left_text': dec.left_text,
                'right_text': dec.right_text,
                'reason': dec.reason,
                'gap_seconds': dec.gap_seconds,
            })

        return sentences, decisions
    finally:
        _resolver_mod._contextual_discourse_restart = original


def load_shadow_data(path: str):
    """Load shadow JSON and convert to Segment objects."""
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    document = data['context']['document']
    segments = []

    for seg_data in document['segments']:
        words = []
        for word_data in seg_data['sentences'][0]['words']:
            tr = word_data['time_range']
            words.append(Word(
                text=word_data['text'],
                time_range=TimeRange(tr['start_seconds'], tr['end_seconds'])
            ))

        sentence = Sentence(
            text=seg_data['text'],
            time_range=TimeRange(
                seg_data['time_range']['start_seconds'],
                seg_data['time_range']['end_seconds']
            ),
            words=tuple(words),
            asr_boundary_word_indexes=seg_data['sentences'][0].get('asr_boundary_word_indexes', ()),
        )

        segment = Segment(
            position=seg_data['position'],
            text=seg_data['text'],
            time_range=TimeRange(
                seg_data['time_range']['start_seconds'],
                seg_data['time_range']['end_seconds']
            ),
            sentences=(sentence,),
        )
        segments.append(segment)

    return segments


def analyze_boundary(left_text, right_text):
    """Analyze the joint dependency for a specific boundary."""
    analyzer = SudachiMorphologicalAnalyzer()
    left_m = analyzer.analyze(left_text)
    right_m = analyzer.analyze(right_text)

    first = right_m[0].part_of_speech[0]
    conjunction = first == "接続詞"
    copular_onset = (first == "助動詞" and right_m[0].conjugation_type == "助動詞-ダ"
                     and len(right_m) >= 2 and right_m[1].part_of_speech[:2] == ("助詞", "接続助詞"))
    deictic_onset = first == "代名詞" and len(right_m) >= 2 and right_m[1].part_of_speech[:2] == ("助詞", "格助詞")

    offset = len(left_text)
    from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _sentence_dependencies
    full = _sentence_dependencies(left_text + right_text)
    onset = next((t for t in full if t.start == offset), None)

    onset_info = None
    if onset:
        onset_info = {
            'start': onset.start,
            'end': onset.end,
            'relation': onset.relation,
            'head_start': onset.head_start,
            'head_end': onset.head_end,
            'part_of_speech': onset.part_of_speech,
        }

    return {
        'left_text': left_text,
        'right_text': right_text,
        'conjunction': conjunction,
        'copular_onset': copular_onset,
        'deictic_onset': deictic_onset,
        'offset': offset,
        'onset_token': onset_info,
        'result_A': _fn_A(left_text, right_text, left_m, right_m),
        'result_B': _ctx_discourse_B(left_text, right_text, left_m, right_m),
    }


def main():
    recordings = {
        '2023-07': 'output/jlpt-n2/.work/20261113_105032_585579/2023年07月N2听力/04d_transcript_omission_shadow.json',
        '2024-07': 'output/jlpt-n2-202512/.work/20261112_092553_710051/2024年07月N2听力/04d_transcript_omission_shadow.json',
        '2025-07': 'output/jlpt-n2-202512/.work/20261112_171708_767800/2025年07月N2听力/04d_transcript_omission_shadow.json',
    }

    all_results = {}

    for name, path in recordings.items():
        if not Path(path).exists():
            print(f"WARNING: {name} not found: {path}")
            continue

        print(f"\n{'='*60}")
        print(f"Processing: {name}")
        print(f"{'='*60}")

        segments = load_shadow_data(path)
        print(f"Loaded {len(segments)} segments")

        # Run A (original)
        print("  Running A (original resolver)...")
        a_sentences, a_decisions = run_resolve_with_fn(segments, _fn_A, f"{name}-A")
        print(f"  A: {len(a_sentences)} sentences, {len(a_decisions)} decisions")

        # Run B (fixed)
        print("  Running B (fixed resolver)...")
        b_sentences, b_decisions = run_resolve_with_fn(segments, _fn_B, f"{name}-B")
        print(f"  B: {len(b_sentences)} sentences, {len(b_decisions)} decisions")

        # Diff decisions
        a_keys = {(d['segment_position'], d['sentence_index'], d['word_index']) for d in a_decisions}
        b_keys = {(d['segment_position'], d['sentence_index'], d['word_index']) for d in b_decisions}

        removed = a_keys - b_keys
        added = b_keys - a_keys

        changes = []
        for key in sorted(removed):
            dec = next(d for d in a_decisions
                       if (d['segment_position'], d['sentence_index'], d['word_index']) == key)
            boundary_analysis = analyze_boundary(dec['left_text'], dec['right_text'])
            changes.append({
                'type': 'removed',
                'key': list(key),
                'decision': dec,
                'boundary_analysis': boundary_analysis,
            })

        for key in sorted(added):
            dec = next(d for d in b_decisions
                       if (d['segment_position'], d['sentence_index'], d['word_index']) == key)
            boundary_analysis = analyze_boundary(dec['left_text'], dec['right_text'])
            changes.append({
                'type': 'added',
                'key': list(key),
                'decision': dec,
                'boundary_analysis': boundary_analysis,
            })

        # Check text integrity
        a_text = ''.join(s['text'] for s in a_sentences)
        b_text = ''.join(s['text'] for s in b_sentences)
        text_intact = a_text == b_text

        all_results[name] = {
            'a_sentences': a_sentences,
            'b_sentences': b_sentences,
            'a_decisions': a_decisions,
            'b_decisions': b_decisions,
            'changes': changes,
            'text_integrity': {
                'a_total_chars': len(a_text),
                'b_total_chars': len(b_text),
                'identical': text_intact,
            },
        }

        print(f"  Changed boundaries: {len(changes)}")
        print(f"  Text integrity: {'OK' if text_intact else 'MISMATCH'}")

        # Print changes
        for change in changes:
            dec = change['decision']
            ba = change['boundary_analysis']
            print(f"  [{change['type']}] {dec['reason']}: "
                  f"{dec['left_text'][-25:]} | {dec['right_text'][:25]}")
            print(f"    copular_onset={ba['copular_onset']}, "
                  f"onset_rel={ba['onset_token']['relation'] if ba['onset_token'] else None}, "
                  f"A={ba['result_A']}, B={ba['result_B']}")

    # Write output
    output_path = Path("output/copular_onset_fix_ab_comparison.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Serialize
    serializable = {}
    for name, data in all_results.items():
        serializable[name] = {
            'changes': data['changes'],
            'total_changes': len(data['changes']),
            'text_integrity': data['text_integrity'],
            'a_decision_count': len(data['a_decisions']),
            'b_decision_count': len(data['b_decisions']),
            'a_sentence_count': len(data['a_sentences']),
            'b_sentence_count': len(data['b_sentences']),
        }

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(serializable, f, ensure_ascii=False, indent=2)

    print(f"\nResults written to: {output_path}")


if __name__ == '__main__':
    main()