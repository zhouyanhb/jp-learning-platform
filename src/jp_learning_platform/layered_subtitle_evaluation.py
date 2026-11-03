"""Evaluate language sentences and display subtitle blocks as separate layers.

Neither evaluator changes pipeline output.  The language evaluator reads the
sentence-boundary artifact; the display evaluator reads the later subtitle
merger artifact.  Keeping the inputs separate prevents a visually necessary
subtitle split from being counted as a linguistic sentence error.
"""

from __future__ import annotations

from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import unicodedata

def evaluate_language_sentences(
    dataset_path: Path,
    artifact_path: Path,
) -> dict[str, object]:
    """Evaluate semantic boundaries inside reviewed text windows only.

    This intentionally does not concatenate sparse review samples.  Concatenating
    them would make every pipeline boundary in the unreviewed audio look like a
    false positive, which is neither a language-sentence result nor useful
    regression evidence.
    """
    dataset = _read_object(dataset_path, "Language dataset")
    artifact = _read_object(artifact_path, "Language artifact")
    samples = dataset.get("samples")
    if not isinstance(samples, list):
        raise ValueError("Language dataset must contain a samples list.")
    stream, hypothesis_boundaries = _sentence_stream(artifact)
    outcomes = [_evaluate_language_sample(sample, stream, hypothesis_boundaries) for sample in samples]
    evaluated = [item for item in outcomes if item["status"] == "evaluated"]
    true_positive = sum(int(item["true_positive"]) for item in evaluated)
    false_positive = sum(int(item["false_positive"]) for item in evaluated)
    false_negative = sum(int(item["false_negative"]) for item in evaluated)
    precision = _ratio(true_positive, true_positive + false_positive)
    recall = _ratio(true_positive, true_positive + false_negative)
    metrics = {
        "precision": precision,
        "recall": recall,
        "f1": _ratio(2 * precision * recall, precision + recall),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "reviewed_samples": len(evaluated),
        "unaligned_samples": len(outcomes) - len(evaluated),
    }
    return {
        "schema_version": 1,
        "layer": "language_sentence",
        "dataset": str(dataset_path),
        "artifact": str(artifact_path),
        "contract": {
            "input_stage": "sentence-boundary-resolution",
            "unit": "semantic sentence boundary",
            "excludes": ["subtitle display wrapping", "cue duration", "cue length"],
        },
        "metrics": metrics,
        "boundary_type_errors": _language_boundary_type_errors(outcomes),
        "errors": {
            "false_negative": [
                item for item in evaluated if item["false_negative"]
            ],
            "false_positive": [
                item for item in evaluated if item["false_positive"]
            ],
            "unaligned_samples": [
                item for item in outcomes if item["status"] != "evaluated"
            ],
        },
        "samples": outcomes,
    }


def evaluate_display_blocks(
    dataset_path: Path,
    artifact_path: Path,
) -> dict[str, object]:
    """Evaluate visual cue cuts without reinterpreting them as sentences.

    A reviewed sample describes either a forbidden split or an allowed split as
    two adjacent text anchors.  The anchors are deliberately text-based rather
    than cue-index-based, so a future implementation can change cue timing
    without invalidating the review set.
    """
    dataset = _read_object(dataset_path, "Display dataset")
    artifact = _read_object(artifact_path, "Display artifact")
    samples = dataset.get("samples")
    if not isinstance(samples, list):
        raise ValueError("Display dataset must contain a samples list.")

    subtitles = _subtitles(artifact)
    stream, boundaries = _subtitle_stream(subtitles)
    outcomes: list[dict[str, object]] = []
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError("Each display sample must be an object.")
        outcomes.append(_evaluate_display_sample(sample, stream, boundaries))

    reviewed = [item for item in outcomes if item["status"] != "unaligned"]
    forbidden = [item for item in reviewed if item["expectation"] == "forbidden"]
    allowed = [item for item in reviewed if item["expectation"] == "allowed"]
    unsafe = [item for item in forbidden if item["observed_boundary"]]
    safe = [item for item in allowed if item["observed_boundary"]]
    crossing = _cross_language_sentence_blocks(subtitles)
    minimum_chars = int(dataset.get("minimum_block_characters", 2))
    orphan = [
        subtitle
        for subtitle in subtitles
        if 0 < len(_semantic_text(str(subtitle.get("text", "")))) < minimum_chars
    ]

    return {
        "schema_version": 1,
        "layer": "display_subtitle_block",
        "dataset": str(dataset_path),
        "artifact": str(artifact_path),
        "contract": {
            "input_stage": "subtitle-merger",
            "unit": "visual subtitle cue",
            "must_not": [
                "cross a language-sentence boundary",
                "cut a reviewed forbidden dependency span",
            ],
        },
        "metrics": {
            "reviewed_samples": len(reviewed),
            "unaligned_samples": len(outcomes) - len(reviewed),
            "unsafe_break_count": len(unsafe),
            "unsafe_break_rate": _ratio(len(unsafe), len(forbidden)),
            "safe_break_coverage": _ratio(len(safe), len(allowed)),
            "cross_language_sentence_block_count": len(crossing),
            "cross_language_sentence_block_rate": _ratio(
                len(crossing), len(subtitles)
            ),
            "orphan_fragment_count": len(orphan),
            "orphan_fragment_rate": _ratio(len(orphan), len(subtitles)),
        },
        "errors": {
            "unsafe_breaks": unsafe,
            "missing_safe_breaks": [
                item for item in allowed if not item["observed_boundary"]
            ],
            "cross_language_sentence_blocks": crossing,
            "orphan_fragments": orphan,
            "unaligned_samples": [
                item for item in outcomes if item["status"] == "unaligned"
            ],
        },
        "samples": outcomes,
    }


def write_layer_evaluation(
    layer: str,
    dataset_path: Path,
    artifact_path: Path,
    output_path: Path,
) -> dict[str, object]:
    if layer == "language":
        report = evaluate_language_sentences(dataset_path, artifact_path)
    elif layer == "display":
        report = evaluate_display_blocks(dataset_path, artifact_path)
    else:
        raise ValueError("layer must be 'language' or 'display'.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def _language_boundary_type_errors(
    outcomes: list[dict[str, object]],
) -> dict[str, dict[str, int]]:
    summaries: dict[str, Counter[str]] = {
        "false_negative": Counter(),
        "false_positive": Counter(),
    }
    for outcome in outcomes:
        if outcome.get("status") != "evaluated":
            continue
        expected_types = outcome.get("expected_boundary_types", {})
        if not isinstance(expected_types, dict):
            expected_types = {}
        for position in outcome.get("missing_positions", []):
            summaries["false_negative"].update(
                expected_types.get(str(position), ["unclassified"])
            )
        if outcome.get("unexpected_positions"):
            summaries["false_positive"].update(["unclassified"])
    return {kind: dict(counter) for kind, counter in summaries.items()}


def _evaluate_language_sample(
    sample: object,
    stream: str,
    hypothesis_boundaries: set[int],
) -> dict[str, object]:
    if not isinstance(sample, dict):
        raise ValueError("Each language sample must be an object.")
    sample_id = str(sample.get("id", ""))
    sentences = sample.get("sentences")
    if not isinstance(sentences, list) or not sentences:
        raise ValueError(f"Language sample {sample_id!r} must contain sentences.")
    texts = [_semantic_text(str(item.get("text", ""))) for item in sentences if isinstance(item, dict)]
    if len(texts) != len(sentences) or not all(texts):
        raise ValueError(f"Language sample {sample_id!r} has invalid sentence text.")
    reference = "".join(texts)
    positions = _all_positions(stream, reference)
    if len(positions) != 1:
        return {
            "id": sample_id,
            "status": "unaligned" if not positions else "ambiguous_anchor",
            "reference_text": reference,
            "matching_positions": list(positions),
        }
    start = positions[0]
    expected_relative, types = _language_expected_boundaries(sample, texts)
    end = start + len(reference)
    observed_relative = {
        position - start
        for position in hypothesis_boundaries
        if start < position < end
    }
    matched = expected_relative.intersection(observed_relative)
    missing = sorted(expected_relative - observed_relative)
    unexpected = sorted(observed_relative - expected_relative)
    return {
        "id": sample_id,
        "status": "evaluated",
        "reference_text": reference,
        "range": [start, end],
        "expected_positions": sorted(expected_relative),
        "observed_positions": sorted(observed_relative),
        "missing_positions": missing,
        "unexpected_positions": unexpected,
        "expected_boundary_types": types,
        "true_positive": len(matched),
        "false_positive": len(unexpected),
        "false_negative": len(missing),
    }


def _language_expected_boundaries(
    sample: dict[str, object], texts: list[str]
) -> tuple[set[int], dict[str, list[str]]]:
    if "boundaries" not in sample:
        position = 0
        inferred: set[int] = set()
        inferred_types: dict[str, list[str]] = {}
        for text in texts[:-1]:
            position += len(text)
            inferred.add(position)
            inferred_types[str(position)] = ["sentence_transition"]
        return inferred, inferred_types
    declared = sample["boundaries"]
    if not isinstance(declared, list):
        raise ValueError("Language sample boundaries must be a list.")
    expected: set[int] = set()
    types: dict[str, list[str]] = {}
    for boundary in declared:
        if not isinstance(boundary, dict) or not isinstance(boundary.get("after_char"), int):
            raise ValueError("Language boundary needs an integer after_char.")
        dimensions = boundary.get("dimensions")
        if isinstance(dimensions, list) and "language_sentence" not in dimensions:
            continue
        position = int(boundary["after_char"])
        if not 0 < position < sum(len(text) for text in texts):
            raise ValueError("Language boundary must fall inside its sample text.")
        expected.add(position)
        raw_types = boundary.get("types", ["unclassified"])
        types[str(position)] = [str(value) for value in raw_types] if isinstance(raw_types, list) else ["unclassified"]
    return expected, types


def _sentence_stream(artifact: dict[str, object]) -> tuple[str, set[int]]:
    try:
        segments = artifact["context"]["document"]["segments"]
    except (KeyError, TypeError) as error:
        raise ValueError("Language artifact does not contain context.document.segments.") from error
    if not isinstance(segments, list):
        raise ValueError("Language artifact segments must be a list.")
    sentences: list[str] = []
    for segment in segments:
        items = segment.get("sentences", []) if isinstance(segment, dict) else []
        if not isinstance(items, list):
            raise ValueError("Language artifact sentence collection must be a list.")
        sentences.extend(
            _semantic_text(str(item.get("text", "")))
            for item in items
            if isinstance(item, dict) and _semantic_text(str(item.get("text", "")))
        )
    if not sentences:
        raise ValueError("Language artifact contains no sentences.")
    boundaries: set[int] = set()
    position = 0
    for index, text in enumerate(sentences):
        position += len(text)
        if index < len(sentences) - 1:
            boundaries.add(position)
    return "".join(sentences), boundaries


def _evaluate_display_sample(
    sample: dict[str, object], stream: str, boundaries: set[int]
) -> dict[str, object]:
    sample_id = str(sample.get("id", ""))
    expectation = str(sample.get("expectation", "forbidden"))
    if expectation not in {"forbidden", "allowed"}:
        raise ValueError(f"Display sample {sample_id!r} has invalid expectation.")
    left = _semantic_text(str(sample.get("left_text", "")))
    right = _semantic_text(str(sample.get("right_text", "")))
    if not left or not right:
        raise ValueError(f"Display sample {sample_id!r} needs left_text and right_text.")
    anchor = left + right
    positions = _all_positions(stream, anchor)
    if not positions:
        return {
            "id": sample_id,
            "expectation": expectation,
            "status": "unaligned",
            "reason": sample.get("reason", ""),
            "anchor": f"{left}|{right}",
            "observed_boundary": False,
        }
    expected_positions = {position + len(left) for position in positions}
    observed = sorted(expected_positions.intersection(boundaries))
    return {
        "id": sample_id,
        "expectation": expectation,
        "status": "evaluated",
        "reason": sample.get("reason", ""),
        "anchor": f"{left}|{right}",
        "observed_boundary": bool(observed),
        "matching_positions": sorted(expected_positions),
        "observed_positions": observed,
    }


def _subtitles(artifact: dict[str, object]) -> list[dict[str, object]]:
    try:
        subtitles = artifact["context"]["document"]["subtitles"]
    except (KeyError, TypeError) as error:
        raise ValueError("Display artifact does not contain context.document.subtitles.") from error
    if not isinstance(subtitles, list) or not all(isinstance(item, dict) for item in subtitles):
        raise ValueError("Display artifact subtitles must be a list of objects.")
    return subtitles


def _subtitle_stream(subtitles: list[dict[str, object]]) -> tuple[str, set[int]]:
    parts: list[str] = []
    boundaries: set[int] = set()
    position = 0
    for index, subtitle in enumerate(subtitles):
        text = _semantic_text(str(subtitle.get("text", "")))
        if not text:
            continue
        parts.append(text)
        position += len(text)
        if index < len(subtitles) - 1:
            boundaries.add(position)
    return "".join(parts), boundaries


def _cross_language_sentence_blocks(
    subtitles: list[dict[str, object]],
) -> list[dict[str, object]]:
    crossings: list[dict[str, object]] = []
    for left, right in zip(subtitles, subtitles[1:]):
        left_source = left.get("source_sentence_index")
        right_source = right.get("source_sentence_index")
        if left_source is None or right_source is None or left_source == right_source:
            continue
        # Adjacent cues are expected to change source sentence.  A crossing cue
        # itself is represented by a cue with multiple source identifiers, which
        # this artifact schema cannot express.  Keep this audit for schema
        # regressions where an invalid source identifier is emitted.
        if not isinstance(left_source, int) or not isinstance(right_source, int):
            crossings.append({"left": left, "right": right, "reason": "invalid_source_sentence_index"})
    return crossings


def _all_positions(text: str, needle: str) -> tuple[int, ...]:
    positions: list[int] = []
    start = 0
    while True:
        position = text.find(needle, start)
        if position < 0:
            return tuple(positions)
        positions.append(position)
        start = position + 1


def _semantic_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(
        character
        for character in normalized
        if not character.isspace()
        and not unicodedata.category(character).startswith(("P", "S"))
    )


def _read_object(path: Path, label: str) -> dict[str, object]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{label} must be a JSON object.")
    return payload


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def main() -> int:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("layer", choices=("language", "display"))
    parser.add_argument("dataset", type=Path)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = write_layer_evaluation(args.layer, args.dataset, args.artifact, args.output)
    metrics = report["metrics"]
    if args.layer == "language":
        print(
            f"precision={metrics['precision']:.4f} "
            f"recall={metrics['recall']:.4f} f1={metrics['f1']:.4f}"
        )
    else:
        print(
            f"unsafe_break_rate={metrics['unsafe_break_rate']:.4f} "
            f"safe_break_coverage={metrics['safe_break_coverage']:.4f}"
        )
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
