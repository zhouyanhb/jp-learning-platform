"""Round 13: Baseline and counterfactual diagnostic for AuditableOverlapTextCleaner."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import Any

from jp_learning_platform.domain import Segment, Sentence, Word, TimeRange
from jp_learning_platform.infrastructure.overlap_text_cleaner import (
    AuditableOverlapTextCleaner,
    _proven_prefix,
    _word_text,
    _compact,
    _overlap_seconds,
)
from jp_learning_platform.infrastructure.japanese_word_normalizer import (
    SudachiMorphologicalAnalyzer,
    JapaneseMorpheme,
)
from jp_learning_platform.workflow.overlap_text_cleanup_stage import (
    OverlapTextCleanupRequest,
    OverlapTextCleanup,
    OverlapTextCleanupDecision,
)


def _load_04a_input_for_sample(
    recording: str,
    run_directory: Path,
) -> tuple[Segment, Segment]:
    """Load the two relevant segments from 04_homophone_resolution.json."""
    input_path = run_directory / recording / "04_homophone_resolution.json"
    with open(input_path) as f:
        data = json.load(f)
    
    segments = data["context"]["document"]["segments"]
    result = {}
    
    # Find segments by position (will be verified by stable_id later)
    for seg in segments:
        pos = seg["position"]
        if pos in TARGET_POSITIONS[recording]:
            result[pos] = _reconstruct_segment(seg)
    
    left_pos, right_pos = TARGET_POSITIONS[recording]
    return result[left_pos], result[right_pos]


def _reconstruct_segment(payload: dict[str, Any]) -> Segment:
    """Reconstruct Segment from JSON payload."""
    sentences = []
    for sent_payload in payload.get("sentences", ()):
        words = []
        for word_payload in sent_payload.get("words", ()):
            words.append(
                Word(
                    text=word_payload["text"],
                    time_range=TimeRange(
                        word_payload["time_range"]["start_seconds"],
                        word_payload["time_range"]["end_seconds"],
                    ),
                    confidence=word_payload.get("confidence"),
                )
            )
        
        sentences.append(
            Sentence(
                text=sent_payload["text"],
                time_range=TimeRange(
                    sent_payload["time_range"]["start_seconds"],
                    sent_payload["time_range"]["end_seconds"],
                ),
                words=tuple(words),
                is_question=sent_payload.get("is_question", False),
                asr_boundary_word_indexes=tuple(
                    sent_payload.get("asr_boundary_word_indexes", ())
                ),
            )
        )
    
    return Segment(
        position=payload["position"],
        text=payload["text"],
        time_range=TimeRange(
            payload["time_range"]["start_seconds"],
            payload["time_range"]["end_seconds"],
        ),
        sentences=tuple(sentences),
    )


def _verify_sample_identity(
    stable_id: str,
    left_segment: Segment,
    right_segment: Segment,
    manifest: list[dict[str, Any]],
) -> dict[str, Any]:
    """Verify that segments match the manifest record for the given stable_id."""
    # Find the manifest record
    record = None
    for item in manifest:
        if item.get("stable_id") == stable_id:
            record = item
            break
    
    if record is None:
        raise ValueError(f"stable_id {stable_id} not found in manifest")
    
    # Verify positions
    assert left_segment.position == record["left_segment_position"], \
        f"Left position mismatch: {left_segment.position} != {record['left_segment_position']}"
    assert right_segment.position == record["right_segment_position"], \
        f"Right position mismatch: {right_segment.position} != {record['right_segment_position']}"
    
    # Verify texts
    assert left_segment.text == record["left_text"], \
        f"Left text mismatch: {left_segment.text!r} != {record['left_text']!r}"
    assert right_segment.text == record["right_text"], \
        f"Right text mismatch: {right_segment.text!r} != {record['right_text']!r}"
    
    # Verify time ranges
    assert abs(left_segment.time_range.end_seconds - record["left_end_seconds"]) < 0.001, \
        f"Left end time mismatch"
    assert abs(right_segment.time_range.start_seconds - record["right_start_seconds"]) < 0.001, \
        f"Right start time mismatch"
    
    return record


def _analyze_prefix_conditions(
    left: Sentence,
    right: Sentence,
    min_duplicate_characters: int,
    max_contiguous_gap_seconds: float,
    anomalous_seconds_per_character: float,
    analyzer: Any,
    max_single_character_gap_seconds: float,
) -> dict[str, Any]:
    """Analyze all conditions for prefix detection."""
    left_text = _compact(left.text)
    prefix = ""
    candidates: list[int] = []
    candidate_details = []
    
    for index, word in enumerate(right.words, start=1):
        prefix += _word_text(word)
        if len(prefix) >= min_duplicate_characters and left_text.endswith(prefix):
            candidates.append(index)
            candidate_details.append({
                "index": index,
                "prefix": prefix,
                "prefix_length": len(prefix),
                "left_ends_with_prefix": left_text.endswith(prefix),
            })
    
    # Check each candidate in reverse order (as the code does)
    condition_checks = []
    for count in reversed(candidates):
        words = right.words[:count]
        
        # Check 1: exact_boundary_text_with_aligned_time_overlap
        all_overlap = all(_overlap_seconds(left.time_range, word.time_range) > 0 for word in words)
        
        # Check 2: exact_boundary_text_with_contiguous_anomalous_alignment
        boundary_gap = words[0].time_range.start_seconds - left.time_range.end_seconds
        contiguous_gap = 0 <= boundary_gap <= max_contiguous_gap_seconds
        anomalous_duration = any(
            word.time_range.duration_seconds / max(len(_word_text(word)), 1) >= anomalous_seconds_per_character
            for word in words
        )
        
        # Check 3: exact_boundary_words_with_contiguous_timing
        contiguous_timing = 0 <= boundary_gap <= max_contiguous_gap_seconds
        
        condition_checks.append({
            "count": count,
            "words": [_word_text(w) for w in words],
            "all_time_overlap": all_overlap,
            "boundary_gap_seconds": boundary_gap,
            "contiguous_gap": contiguous_gap,
            "anomalous_duration": anomalous_duration,
            "contiguous_timing": contiguous_timing,
        })
    
    # Check single-character strategies
    single_char_check = None
    if analyzer is not None and left.words and len(right.words) >= 2:
        repeated = _word_text(right.words[0])
        repeated_unicode = unicodedata.category(repeated)
        
        # Check Unicode category
        is_lo = repeated_unicode == "Lo"
        
        gap = right.words[0].time_range.start_seconds - left.time_range.end_seconds
        gap_in_range = 0 <= gap <= max_contiguous_gap_seconds
        
        single_char_check = {
            "repeated_char": repeated,
            "unicode_category": repeated_unicode,
            "is_Lo": is_lo,
            "gap_seconds": gap,
            "gap_in_range": gap_in_range,
            "left_text_ends_with_repeated": _word_text(right.words[0]) in _compact(left.text),
        }
    
    return {
        "left_text": left_text,
        "right_words": [_word_text(w) for w in right.words],
        "candidates": candidates,
        "candidate_details": candidate_details,
        "condition_checks": condition_checks,
        "single_char_check": single_char_check,
    }


# Target samples and their expected positions
TARGET_SAMPLES = {
    "2016年07月N2听力_nov13_27b37ae6_200_201": {
        "recording": "2016年07月N2听力",
        "stable_id": "2016年07月N2听力_nov13_27b37ae6_200_201",
    },
    "2015年12月N2听力_nov13_f1538b61_331_332": {
        "recording": "2015年12月N2听力",
        "stable_id": "2015年12月N2听力_nov13_f1538b61_331_332",
    },
}

TARGET_POSITIONS = {
    "2016年07月N2听力": (200, 201),
    "2015年12月N2听力": (331, 332),
}

RUN_DIRECTORY = Path("output/jlpt-n2/.work/20261113_105032_585579")
MANIFEST_PATH = Path("experiments/boundary-candidate-extraction-20251211-v2/annotation_output_v3/samples_manifest.json")
OUTPUT_DIR = Path("experiments/round13-overlap-cleaner-baseline")


def main() -> None:
    """Run baseline and counterfactual experiments."""
    # Load manifest
    with open(MANIFEST_PATH) as f:
        manifest = json.load(f)
    
    # Initialize morphological analyzer (production configuration)
    try:
        analyzer = SudachiMorphologicalAnalyzer()
        has_analyzer = True
    except Exception as e:
        print(f"Warning: Could not initialize SudachiMorphologicalAnalyzer: {e}")
        analyzer = None
        has_analyzer = False
    
    results = {
        "experiment_a_baseline": {},
        "experiment_b_counterfactual": {},
    }
    
    # Experiment A: Baseline (production configuration)
    print("=== Experiment A: Baseline ===")
    baseline_cleaner = AuditableOverlapTextCleaner(
        morphological_analyzer=analyzer if has_analyzer else None
    )
    
    for sample_key, sample_info in TARGET_SAMPLES.items():
        print(f"\nProcessing {sample_key}...")
        recording = sample_info["recording"]
        stable_id = sample_info["stable_id"]
        
        # Load segments from 04_homophone_resolution.json
        left_segment, right_segment = _load_04a_input_for_sample(recording, RUN_DIRECTORY)
        
        # Verify against manifest
        manifest_record = _verify_sample_identity(
            stable_id, left_segment, right_segment, manifest
        )
        
        # Analyze conditions
        left_sentence = left_segment.sentences[-1] if left_segment.sentences else None
        right_sentence = right_segment.sentences[0] if right_segment.sentences else None
        
        if not left_sentence or not right_sentence:
            print(f"  Skipping {sample_key}: missing sentences")
            continue
        
        condition_analysis = _analyze_prefix_conditions(
            left_sentence,
            right_sentence,
            baseline_cleaner.min_duplicate_characters,
            baseline_cleaner.max_contiguous_gap_seconds,
            baseline_cleaner.anomalous_seconds_per_character,
            analyzer if has_analyzer else None,
            baseline_cleaner.max_single_character_gap_seconds,
        )
        
        # Call _proven_prefix
        prefix_count, reason, evidence = _proven_prefix(
            left_sentence,
            right_sentence,
            baseline_cleaner.min_duplicate_characters,
            baseline_cleaner.max_contiguous_gap_seconds,
            baseline_cleaner.anomalous_seconds_per_character,
            analyzer if has_analyzer else None,
            baseline_cleaner.max_single_character_gap_seconds,
        )
        
        # Create request with just these two segments
        request = OverlapTextCleanupRequest(
            source_path=Path(f"/fake/{recording}.mp3"),
            working_directory=Path("/fake/work"),
            run_id="diagnostic",
            segments=(left_segment, right_segment),
        )
        
        # Call clean
        cleanup = baseline_cleaner.clean(request)
        
        results["experiment_a_baseline"][stable_id] = {
            "manifest_record": manifest_record,
            "input_segments": {
                "left": {
                    "position": left_segment.position,
                    "text": left_segment.text,
                    "time_range": {
                        "start": left_segment.time_range.start_seconds,
                        "end": left_segment.time_range.end_seconds,
                    },
                    "sentence_text": left_sentence.text,
                    "sentence_words": [_word_text(w) for w in left_sentence.words],
                },
                "right": {
                    "position": right_segment.position,
                    "text": right_segment.text,
                    "time_range": {
                        "start": right_segment.time_range.start_seconds,
                        "end": right_segment.time_range.end_seconds,
                    },
                    "sentence_text": right_sentence.text,
                    "sentence_words": [_word_text(w) for w in right_sentence.words],
                },
            },
            "condition_analysis": condition_analysis,
            "proven_prefix_result": {
                "prefix_count": prefix_count,
                "reason": reason,
                "evidence": list(evidence),
            },
            "clean_result": {
                "decisions_count": len(cleanup.decisions),
                "decisions": [
                    {
                        "previous_segment_position": d.previous_segment_position,
                        "segment_position": d.segment_position,
                        "original_text": d.original_text,
                        "deleted_text": d.deleted_text,
                        "deletion_start": d.deletion_start,
                        "deletion_end": d.deletion_end,
                        "deleted_time_range": {
                            "start": d.deleted_time_range.start_seconds,
                            "end": d.deleted_time_range.end_seconds,
                        },
                        "time_overlap_seconds": d.time_overlap_seconds,
                        "boundary_gap_seconds": d.boundary_gap_seconds,
                        "reason": d.reason,
                        "evidence": list(d.evidence),
                    }
                    for d in cleanup.decisions
                ],
                "output_segments_count": len(cleanup.segments),
                "output_segments": [
                    {
                        "position": seg.position,
                        "text": seg.text,
                        "time_range": {
                            "start": seg.time_range.start_seconds,
                            "end": seg.time_range.end_seconds,
                        },
                    }
                    for seg in cleanup.segments
                ],
            },
        }
    
    # Experiment B: Counterfactual (min_duplicate_characters=1)
    print("\n=== Experiment B: Counterfactual ===")
    counterfactual_cleaner = AuditableOverlapTextCleaner(
        min_duplicate_characters=1,
        morphological_analyzer=analyzer if has_analyzer else None
    )
    
    for sample_key, sample_info in TARGET_SAMPLES.items():
        print(f"\nProcessing {sample_key}...")
        recording = sample_info["recording"]
        stable_id = sample_info["stable_id"]
        
        # Load segments from 04_homophone_resolution.json
        left_segment, right_segment = _load_04a_input_for_sample(recording, RUN_DIRECTORY)
        
        # Analyze conditions with min_duplicate_characters=1
        left_sentence = left_segment.sentences[-1] if left_segment.sentences else None
        right_sentence = right_segment.sentences[0] if right_segment.sentences else None
        
        if not left_sentence or not right_sentence:
            print(f"  Skipping {sample_key}: missing sentences")
            continue
        
        condition_analysis = _analyze_prefix_conditions(
            left_sentence,
            right_sentence,
            counterfactual_cleaner.min_duplicate_characters,
            counterfactual_cleaner.max_contiguous_gap_seconds,
            counterfactual_cleaner.anomalous_seconds_per_character,
            analyzer if has_analyzer else None,
            counterfactual_cleaner.max_single_character_gap_seconds,
        )
        
        # Call _proven_prefix
        prefix_count, reason, evidence = _proven_prefix(
            left_sentence,
            right_sentence,
            counterfactual_cleaner.min_duplicate_characters,
            counterfactual_cleaner.max_contiguous_gap_seconds,
            counterfactual_cleaner.anomalous_seconds_per_character,
            analyzer if has_analyzer else None,
            counterfactual_cleaner.max_single_character_gap_seconds,
        )
        
        # Create request with just these two segments
        request = OverlapTextCleanupRequest(
            source_path=Path(f"/fake/{recording}.mp3"),
            working_directory=Path("/fake/work"),
            run_id="diagnostic",
            segments=(left_segment, right_segment),
        )
        
        # Call clean
        cleanup = counterfactual_cleaner.clean(request)
        
        # Analyze what was deleted
        deleted_words = []
        remaining_words = []
        if cleanup.decisions:
            decision = cleanup.decisions[0]
            deleted_text = decision.deleted_text
            # Find which words were deleted
            right_words_text = [_word_text(w) for w in right_sentence.words]
            deleted_words = [deleted_text]
            # Remaining words from output segment
            if len(cleanup.segments) > 1:
                output_right = cleanup.segments[1]
                if output_right.sentences:
                    remaining_words = [_word_text(w) for w in output_right.sentences[0].words]
        
        results["experiment_b_counterfactual"][stable_id] = {
            "config": {
                "min_duplicate_characters": counterfactual_cleaner.min_duplicate_characters,
                "max_contiguous_gap_seconds": counterfactual_cleaner.max_contiguous_gap_seconds,
                "max_single_character_gap_seconds": counterfactual_cleaner.max_single_character_gap_seconds,
                "anomalous_seconds_per_character": counterfactual_cleaner.anomalous_seconds_per_character,
            },
            "condition_analysis": condition_analysis,
            "proven_prefix_result": {
                "prefix_count": prefix_count,
                "reason": reason,
                "evidence": list(evidence),
            },
            "clean_result": {
                "decisions_count": len(cleanup.decisions),
                "decisions": [
                    {
                        "previous_segment_position": d.previous_segment_position,
                        "segment_position": d.segment_position,
                        "original_text": d.original_text,
                        "deleted_text": d.deleted_text,
                        "deletion_start": d.deletion_start,
                        "deletion_end": d.deletion_end,
                        "deleted_time_range": {
                            "start": d.deleted_time_range.start_seconds,
                            "end": d.deleted_time_range.end_seconds,
                        },
                        "time_overlap_seconds": d.time_overlap_seconds,
                        "boundary_gap_seconds": d.boundary_gap_seconds,
                        "reason": d.reason,
                        "evidence": list(d.evidence),
                    }
                    for d in cleanup.decisions
                ],
                "output_segments_count": len(cleanup.segments),
                "output_segments": [
                    {
                        "position": seg.position,
                        "text": seg.text,
                        "time_range": {
                            "start": seg.time_range.start_seconds,
                            "end": seg.time_range.end_seconds,
                        },
                        "sentences": [
                            {
                                "text": sent.text,
                                "time_range": {
                                    "start": sent.time_range.start_seconds,
                                    "end": sent.time_range.end_seconds,
                                },
                                "words": [_word_text(w) for w in sent.words],
                            }
                            for sent in seg.sentences
                        ],
                    }
                    for seg in cleanup.segments
                ],
                "deleted_words": deleted_words,
                "remaining_words": remaining_words,
            },
        }
    
    # Write results
    output_path = OUTPUT_DIR / "experiment_results.json"
    with open(output_path, "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    
    print(f"\n=== Results written to {output_path} ===")


if __name__ == "__main__":
    main()
