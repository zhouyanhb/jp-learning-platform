from __future__ import annotations

import json
from pathlib import Path

from jp_learning_platform.layered_subtitle_evaluation import (
    evaluate_display_blocks,
    evaluate_language_sentences,
)


def _write_json(path: Path, payload: dict[str, object]) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _sentence_artifact(sentences: tuple[str, ...]) -> dict[str, object]:
    return {
        "context": {
            "document": {
                "segments": [
                    {"sentences": [{"text": text} for text in sentences]}
                ]
            }
        }
    }


def _display_artifact(parts: tuple[tuple[str, int], ...]) -> dict[str, object]:
    return {
        "context": {
            "document": {
                "subtitles": [
                    {
                        "index": index,
                        "text": text,
                        "source_sentence_index": source_sentence_index,
                    }
                    for index, (text, source_sentence_index) in enumerate(parts, start=1)
                ]
            }
        }
    }


def test_language_layer_delegates_only_to_sentence_artifact(tmp_path: Path) -> None:
    dataset = {
        "samples": [
            {
                "id": "sample",
                "sentences": [{"text": "今日は晴れです"}, {"text": "散歩します"}],
            }
        ]
    }
    dataset_path = _write_json(tmp_path / "dataset.json", dataset)
    artifact_path = _write_json(
        tmp_path / "artifact.json", _sentence_artifact(("今日は晴れです。", "散歩します。"))
    )

    report = evaluate_language_sentences(dataset_path, artifact_path)

    assert report["layer"] == "language_sentence"
    assert report["metrics"]["f1"] == 1.0
    assert report["contract"]["input_stage"] == "sentence-boundary-resolution"


def test_display_layer_reports_forbidden_and_allowed_cuts_independently(
    tmp_path: Path,
) -> None:
    dataset = {
        "samples": [
            {
                "id": "forbidden",
                "expectation": "forbidden",
                "left_text": "言っています",
                "right_text": "か",
            },
            {
                "id": "allowed",
                "expectation": "allowed",
                "left_text": "方法を試して",
                "right_text": "みましょう",
            },
        ]
    }
    artifact = _display_artifact(
        (("何と言っています", 0), ("か", 0), ("方法を試して", 1), ("みましょう", 1))
    )
    report = evaluate_display_blocks(
        _write_json(tmp_path / "dataset.json", dataset),
        _write_json(tmp_path / "artifact.json", artifact),
    )

    assert report["layer"] == "display_subtitle_block"
    assert report["metrics"]["unsafe_break_count"] == 1
    assert report["metrics"]["safe_break_coverage"] == 1.0
    assert report["metrics"]["orphan_fragment_count"] == 1


def test_language_layer_does_not_score_exam_structure_as_sentence_boundary(
    tmp_path: Path,
) -> None:
    dataset = {
        "samples": [
            {
                "id": "structure",
                "sentences": [{"text": "1番"}, {"text": "大学で話しています"}],
                "boundaries": [
                    {
                        "after_char": 2,
                        "types": ["exam_structure"],
                        "dimensions": ["content_structure"],
                    }
                ],
            }
        ]
    }
    report = evaluate_language_sentences(
        _write_json(tmp_path / "dataset.json", dataset),
        _write_json(
            tmp_path / "artifact.json",
            _sentence_artifact(("1番大学で話しています",)),
        ),
    )

    assert report["metrics"]["false_negative"] == 0
