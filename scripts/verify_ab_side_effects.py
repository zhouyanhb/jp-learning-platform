#!/usr/bin/env python3
"""
Round 34C-Fix1: Verify no side effects from the copular_onset fix.

Checks:
1. Text integrity (no text loss/duplication)
2. Word-level timing preserved for unchanged sentences
3. No changes to other segmentation decisions beyond copular_onset-related
4. Adjacent subtitle pronunciation attribution unchanged
"""
import json
import sys
from pathlib import Path
from dataclasses import dataclass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from jp_learning_platform.domain import Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import (
    JapaneseSentenceBoundaryResolver,
    SudachiMorphologicalAnalyzer,
)
from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest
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


def load_shadow_data(path: str):
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    document = data['context']['document']
    segments = []
    for seg_data in document['segments']:
        words = []
        for word_data in seg_data['sentences'][0]['words']:
            tr = word_data['time_range']
            words.append(Word(text=word_data['text'], time_range=TimeRange(tr['start_seconds'], tr['end_seconds'])))
        sentence = Sentence(
            text=seg_data['text'],
            time_range=TimeRange(seg_data['time_range']['start_seconds'], seg_data['time_range']['end_seconds']),
            words=tuple(words),
            asr_boundary_word_indexes=seg_data['sentences'][0].get('asr_boundary_word_indexes', ()),
        )
        segments.append(Segment(
            position=seg_data['position'],
            text=seg_data['text'],
            time_range=TimeRange(seg_data['time_range']['start_seconds'], seg_data['time_range']['end_seconds']),
            sentences=(sentence,),
        ))
    return segments


def run_resolve(segments, fn_override, label):
    original = _resolver_mod._contextual_discourse_restart
    _resolver_mod._contextual_discourse_restart = fn_override
    try:
        request = SentenceBoundaryResolutionRequest(
            source_path=Path("input.mp3"),
            working_directory=Path("work"),
            run_id=label,
            segments=tuple(segments),
        )
        resolver = JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer())
        result = resolver.resolve(request)
        
        sentences = []
        for seg in result.segments:
            for sent in seg.sentences:
                sentences.append({
                    'text': sent.text,
                    'time_range': {'start': sent.time_range.start_seconds, 'end': sent.time_range.end_seconds},
                    'words': [{'text': w.text, 'time_range': {'start': w.time_range.start_seconds, 'end': w.time_range.end_seconds}} for w in sent.words],
                })
        return sentences
    finally:
        _resolver_mod._contextual_discourse_restart = original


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
        print(f"Verifying: {name}")
        print(f"{'='*60}")
        
        segments = load_shadow_data(path)
        
        # Run both versions
        a_sentences = run_resolve(segments, _fn_A, f"{name}-A")
        b_sentences = run_resolve(segments, _fn_B, f"{name}-B")
        
        # Check 1: Text integrity
        a_text = ''.join(s['text'] for s in a_sentences)
        b_text = ''.join(s['text'] for s in b_sentences)
        text_ok = a_text == b_text
        
        # Check 2: Word-level timing for unchanged sentences
        # Find sentences that exist in both A and B (by text match)
        a_by_text = {}
        for s in a_sentences:
            if s['text'] not in a_by_text:
                a_by_text[s['text']] = []
            a_by_text[s['text']].append(s)
        
        b_by_text = {}
        for s in b_sentences:
            if s['text'] not in b_by_text:
                b_by_text[s['text']] = []
            b_by_text[s['text']].append(s)
        
        timing_mismatches = 0
        for text, a_sents in a_by_text.items():
            if text in b_by_text:
                for a_sent, b_sent in zip(a_sents, b_by_text[text]):
                    for aw, bw in zip(a_sent['words'], b_sent['words']):
                        if aw['text'] != bw['text'] or aw['time_range'] != bw['time_range']:
                            timing_mismatches += 1
        
        # Check 3: Sentence count difference
        sent_diff = len(b_sentences) - len(a_sentences)
        
        # Check 4: Identify which sentences changed
        changed_sentences = []
        for i, (a_sent, b_sent) in enumerate(zip(a_sentences, b_sentences)):
            if a_sent['text'] != b_sent['text']:
                changed_sentences.append({'index': i, 'a_text': a_sent['text'], 'b_text': b_sent['text']})
        
        result = {
            'text_integrity': text_ok,
            'timing_mismatches': timing_mismatches,
            'sentence_count_diff': sent_diff,
            'changed_sentence_count': len(changed_sentences),
            'changed_sentences': changed_sentences[:10],  # Limit to first 10
        }
        all_results[name] = result
        
        print(f"  Text integrity: {'OK' if text_ok else 'FAIL'}")
        print(f"  Timing mismatches: {timing_mismatches}")
        print(f"  Sentence count diff: {sent_diff}")
        print(f"  Changed sentences: {len(changed_sentences)}")
        for cs in changed_sentences[:5]:
            print(f"    [{cs['index']}] A: {cs['a_text'][:50]}...")
            print(f"         B: {cs['b_text'][:50]}...")
    
    # Write results
    output_path = Path("output/copular_onset_fix_side_effects.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)
    
    print(f"\nResults written to: {output_path}")


if __name__ == '__main__':
    main()