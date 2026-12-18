"""Adapter for the historical Round 24 JSON/CSV + generator + run-log schema.

No model execution. Require original logged PCM and emission frame counts.
The original recording path is bound to the generator's script-relative
path; historical recording bytes cannot be authenticated without a digest.
"""
import ast
import csv
import hashlib
import json
import math
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ctc_evidence_loader import (
    CTCEvidenceLoader, CTCEvidenceResult, CTCEvidenceAnchor, CoordinateContext,
)

HISTORICAL_SAMPLE_RATE = 16000


@dataclass
class AdapterStatus:
    status: str
    reason: Optional[str] = None
    conflicts: Optional[list[str]] = None


@dataclass
class HistoricalEvidenceResult:
    sample_id: str
    target_text: str
    status: AdapterStatus
    anchors: list[CTCEvidenceAnchor]
    evidence_paths: list[str]
    frame_duration: Optional[float] = None
    coordinate_context: Optional[CoordinateContext] = None
    standardized_evidence_path: Optional[Path] = None
    loader_result: Optional[CTCEvidenceResult] = None
    # Loader's frozen anchor type has no token_id field. Keep a parallel
    # per-position provenance record instead of modifying its data model.
    anchor_provenance: list[dict] = field(default_factory=list)
    provenance: dict = field(default_factory=dict)


class EvidenceError(ValueError):
    def __init__(self, status, reason, conflicts=None):
        super().__init__(reason)
        self.status = status
        self.conflicts = conflicts


def _blocked(reason):
    raise EvidenceError("BLOCKED", reason)


def _invalid(reason):
    raise EvidenceError("INVALID", reason)


def _finite(value, label):
    if value is None:
        _blocked(f"Missing {label}")
    if type(value) not in (int, float) or not math.isfinite(value):
        _invalid(f"Invalid {label}")
    return value


def _integer(value, label, minimum=0):
    if value is None:
        _blocked(f"Missing {label}")
    if type(value) is not int or value < minimum:
        _invalid(f"Invalid {label}")
    return value


def _required_text(value, label):
    if value is None or value == "":
        _blocked(f"Missing {label}")
    if not isinstance(value, str) or not value.strip():
        _invalid(f"Invalid {label}")
    return value


def _read(path):
    try:
        return path.read_bytes()
    except OSError as exc:
        _blocked(f"Cannot read {path}: {exc}")


def _json(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                _invalid(f"Duplicate JSON key: {k}")
            result[k] = v
        return result
    def constant(value):
        _invalid(f"Non-finite JSON constant: {value}")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def _parse_anchor(row, index):
    if not isinstance(row, dict):
        _invalid(f"Anchor {index} must be an object")
    if "target_index" in row and _integer(row["target_index"], "target_index") != index:
        _invalid(f"Invalid target_index at {index}")
    char = _required_text(row.get("char"), f"char at {index}")
    frame = _integer(row.get("frame"), f"frame at {index}")
    time = _finite(row.get("time"), f"time at {index}")
    prob = _finite(row.get("probability"), f"probability at {index}")
    token = _integer(row.get("token_id"), f"token_id at {index}")
    if time < 0 or not 0 <= prob <= 1:
        _invalid(f"Invalid time/probability at {index}")
    return dict(char=char, frame=frame, time=time, probability=prob, token_id=token)


def _csv_rows(raw):
    import io
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")), strict=True)
    columns = {"char", "frame", "time", "probability", "token_id"}
    if reader.fieldnames is None or set(reader.fieldnames) != columns or len(reader.fieldnames) != len(columns):
        _invalid("Invalid CSV header")
    rows = []
    for i, row in enumerate(reader):
        if None in row:
            _invalid(f"Extra CSV fields at {i}")
        if any(row.get(k) in (None, "") for k in columns):
            _blocked(f"Missing CSV field at {i}")
        rows.append(_parse_anchor(dict(
            char=row["char"], frame=int(row["frame"]), time=float(row["time"]),
            probability=float(row["probability"]), token_id=int(row["token_id"])
        ), i))
    return rows


def _script_context(raw, script_path):
    """Read only static assignments and known generation formula; never execute code."""
    tree = ast.parse(raw.decode("utf-8"))
    # Restricted evaluator for numeric window constants and simple arithmetic.
    values = {}
    def scalar(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float, str):
            return node.value
        if isinstance(node, ast.Name) and node.id in values:
            return values[node.id]
        if isinstance(node, ast.BinOp):
            a, b = scalar(node.left), scalar(node.right)
            if type(a) in (int, float) and type(b) in (int, float):
                if isinstance(node.op, ast.Add):
                    return a + b
                if isinstance(node.op, ast.Sub):
                    return a - b
                if isinstance(node.op, ast.Div):
                    return a / b
                if isinstance(node.op, ast.Mult):
                    return a * b
        raise ValueError("Unsupported static expression")
    assignments = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value
                    try:
                        values[target.id] = scalar(node.value)
                    except ValueError:
                        pass
    path_expr = assignments.get("MP3_PATH")
    if not (isinstance(path_expr, ast.Call) and isinstance(path_expr.func, ast.Name)
            and path_expr.func.id == "Path" and len(path_expr.args) == 1
            and not path_expr.keywords and isinstance(path_expr.args[0], ast.Constant)
            and isinstance(path_expr.args[0].value, str)):
        _blocked("Unsupported generator recording-path declaration")
    recorded_path = Path(path_expr.args[0].value)
    # The historical generator uses cwd-relative paths. Resolve under its
    # experiment directory as the reproducible intended launch convention;
    # the original cwd is not recorded by the truncated log.
    resolved = (script_path.parent / recorded_path).resolve()
    required = (
        'full_audio = decode_full_audio(MP3_PATH)',
        'start_sample_diag = round(DIAGNOSTIC_WINDOW_START * 16000)',
        'end_sample_diag = round(DIAGNOSTIC_WINDOW_END * 16000)',
        'diagnostic_audio = full_audio[start_sample_diag:end_sample_diag]',
        'num_frames = emission.shape[0]',
        'frame_duration = len(diagnostic_audio) / num_frames / 16000',
        'frame_time = DIAGNOSTIC_WINDOW_START + frame * frame_duration',
    )
    # Match syntax as AST rather than arbitrary strings/comments.
    statements = {ast.dump(n, include_attributes=False) for n in ast.walk(tree)
                  if isinstance(n, ast.Assign)}
    if any(ast.dump(ast.parse(line).body[0], include_attributes=False) not in statements
           for line in required):
        _blocked("Unsupported generator coordinate formula")
    # Require the actual ffmpeg command arguments and sample-range assertion.
    ffmpeg = next((n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                   and n.name == "decode_full_audio"), None)
    if ffmpeg is None:
        _blocked("Missing generator decoder")
    lists = [n for n in ast.walk(ffmpeg) if isinstance(n, ast.List)]
    args = [[e.value if isinstance(e, ast.Constant) else None for e in n.elts] for n in lists]
    if not any(a[i:i+2] == ["-ar", "16000"] and "-ac" in a
               and a[a.index("-ac")+1:a.index("-ac")+2] == ["1"]
               for a in args for i in range(len(a))):
        _blocked("Cannot verify 16kHz mono generator decoding")
    start = _finite(values.get("DIAGNOSTIC_WINDOW_START"), "generator window start")
    end = _finite(values.get("DIAGNOSTIC_WINDOW_END"), "generator window end")
    target = _required_text(values.get("TARGET_TEXT"), "generator target text")
    # The generator writes a literal source label in results.json. Verify
    # that declaration as well as the independently resolved decoder path.
    source_labels = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "results_json" for t in node.targets) and isinstance(node.value, ast.Dict):
            for k, val in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and k.value == "source":
                    if isinstance(val, ast.Constant) and isinstance(val.value, str):
                        source_labels.append(val.value)
    if len(source_labels) != 1:
        _blocked("Unsupported generator results source declaration")
    if Path(source_labels[0]).name != resolved.name:
        _invalid("Generator results source label conflicts with decoder path")
    if not 0 <= start < end:
        _invalid("Invalid generator window")
    return resolved, start, end, target, source_labels[0]


_LOG_TOKEN = re.compile(r"^\s*\[(\d+)\] '(.+?)' -> token ID (\d+)\s*$", re.M)
_LOG_ALIGN = re.compile(r"^\s*'(.+?)': frame (\d+), time (\d+\.\d{3})s, prob (\d+\.\d{6})\s*$", re.M)


def _log_context(raw, start, end, anchors):
    text = raw.decode("utf-8")
    if "SUCCESS: Target characters found in CTC path" not in text:
        _blocked("Missing successful alignment record in run log")
    logged_windows = re.findall(r"^\s*Diagnostic window: (\d+\.\d{3}) ~ (\d+\.\d{3})s[ \t]*$", text, re.M)
    if len(logged_windows) != 1:
        _blocked("Missing or ambiguous logged diagnostic window")
    if logged_windows[0] != (f"{start:.3f}", f"{end:.3f}"):
        _invalid("Logged diagnostic window conflicts with generator")
    logged_targets = re.findall(r"^[ \t]*Target text: (.+?)[ \t]*$", text, re.M)
    if len(logged_targets) != 1:
        _blocked("Missing or ambiguous logged target text")
    if logged_targets[0] != "".join(a["char"] for a in anchors):
        _invalid("Logged target text conflicts with anchor sequence")
    tokens = _LOG_TOKEN.findall(text)
    rows = _LOG_ALIGN.findall(text)
    if len(tokens) != len(anchors) or len(rows) != len(anchors):
        _blocked("Incomplete per-character run log")
    for i, (a, t, r) in enumerate(zip(anchors, tokens, rows)):
        if (int(t[0]), t[1], int(t[2])) != (i, a["char"], a["token_id"]):
            _invalid(f"Run-log token mismatch at {i}")
        if (r[0], int(r[1]), r[2], r[3]) != (
            a["char"], a["frame"], f'{a["time"]:.3f}', f'{a["probability"]:.6f}'
        ):
            _invalid(f"Run-log alignment mismatch at {i}")
    samples = round(end * 16000) - round(start * 16000)
    if samples <= 0:
        _invalid("Empty generator PCM window")
    def optional_count(pattern, label):
        matches = re.findall(pattern, text, re.M)
        if not matches:
            return None
        if len(matches) != 1 or int(matches[0]) <= 0:
            _invalid(f"Invalid/ambiguous {label} in run log")
        return int(matches[0])
    pcm_count = optional_count(r"^\s*Diagnostic window samples: (\d+) \(\d+\.\d{3}s\)[ \t]*$", "PCM samples")
    frame_count = optional_count(r"^\s*CTC frames: (\d+)[ \t]*$", "CTC frames")
    if pcm_count is not None and pcm_count != samples:
        _invalid("Recorded PCM sample count disagrees with generator window")
    if pcm_count is None or frame_count is None:
        _blocked("Missing directly recorded PCM sample count or CTC frame count")
    total = optional_count(r"^\s*Total samples: (\d+) \(\d+\.\d{3}s\)[ \t]*$", "total PCM samples")
    if total is None:
        _blocked("Missing total PCM sample count")
    if round(end * 16000) > total:
        _invalid("Diagnostic window outside recorded PCM length")
    rms = optional_count(r"^\s*RMS frames: (\d+)[ \t]*$", "RMS frames")
    expected_rms = 1 + (samples - 320) // 160 if samples >= 320 else 0
    if rms is not None and rms != expected_rms:
        _invalid("Run-log RMS frame count disagrees with generator window")
    duration = samples / 16000
    max_frame = max(a["frame"] for a in anchors)
    frame_basis = "recorded_ctc_frames"
    if frame_count <= max_frame:
        _invalid("Frame index outside emission")
    frame_duration = duration / frame_count
    logged_duration = re.findall(r"^\s*Frame duration: (\d+\.\d{3})ms\s*$", text, re.M)
    if len(logged_duration) != 1:
        _blocked("Missing or ambiguous logged frame duration")
    if logged_duration[0] != f"{frame_duration * 1000:.3f}":
        _invalid("Logged frame duration conflicts with recorded counts")
    for i, a in enumerate(anchors):
        expected = start + a["frame"] * frame_duration
        if not math.isclose(a["time"], expected, rel_tol=0, abs_tol=1e-9):
            _invalid(f"Frame/time formula mismatch at {i}")
    return samples, frame_count, frame_duration, frame_basis, "recorded_pcm_samples", total


class HistoricalEvidenceAdapter:
    """Normalize historical evidence and propagate the frozen Loader's result."""
    def __init__(self, base_path=".", output_dir=None):
        self.base_path = Path(base_path).resolve()
        self.loader = CTCEvidenceLoader(str(self.base_path))
        self.output_dir = Path(output_dir).resolve() if output_dir is not None else None

    def _path(self, path):
        return (self.base_path / Path(path)).resolve()

    def adapt_evidence(self, sample_id, target_text, json_path=None, csv_path=None,
                       source_audio=None, expected_sample_rate=HISTORICAL_SAMPLE_RATE,
                       *, generator_path=None, run_log_path=None):
        evidence_paths = [str(p) for p in (json_path, csv_path) if p is not None]
        def reject(status, reason, conflicts=None):
            return HistoricalEvidenceResult(sample_id, target_text,
                AdapterStatus(status, reason, conflicts), [], evidence_paths)
        try:
            if not json_path and not csv_path:
                _blocked("At least one evidence source required")
            _required_text(target_text, "target_text")
            _required_text(source_audio, "source_audio")
            if _integer(expected_sample_rate, "expected_sample_rate", 1) != 16000:
                _invalid("Unsupported expected_sample_rate")
            if not json_path:
                _blocked("Missing JSON diagnostic_window and recording context")
            jp = self._path(json_path)
            raw_json = _read(jp)
            data = _json(raw_json)
            if not isinstance(data, dict):
                _invalid("JSON evidence must be an object")
            success = data.get("alignment_success")
            if success is None:
                _blocked("Missing alignment_success")
            if type(success) is not bool:
                _invalid("Invalid alignment_success")
            if not success:
                _blocked("Historical alignment failed")
            if _required_text(data.get("target_text"), "JSON target_text") != target_text:
                _invalid("JSON target_text conflicts with requested target")
            if "target_chars" in data and data["target_chars"] != list(target_text):
                _invalid("JSON target_chars conflict")
            if "sample_rate" in data and _integer(data["sample_rate"], "JSON sample_rate", 1) != 16000:
                _invalid("JSON sample_rate conflicts with generator")
            original_source = _required_text(data.get("source"), "JSON source")
            diag = data.get("diagnostic_window")
            if diag is None:
                _blocked("Missing diagnostic_window")
            if not isinstance(diag, dict):
                _invalid("Invalid diagnostic_window")
            start = _finite(diag.get("start"), "window start")
            end = _finite(diag.get("end"), "window end")
            if not 0 <= start < end:
                _invalid("Invalid diagnostic_window interval")
            arr = data.get("char_alignments")
            if arr is None:
                _blocked("Missing char_alignments")
            if not isinstance(arr, list):
                _invalid("char_alignments must be a list")
            if not arr:
                _blocked("Empty char_alignments")
            anchors = [_parse_anchor(a, i) for i, a in enumerate(arr)]
            if len(anchors) != len(target_text):
                _invalid(f"Anchor count mismatch: expected {len(target_text)}, got {len(anchors)}")
            for i, a in enumerate(anchors):
                raw_anchor = arr[i]
                if "sample_rate" in raw_anchor and _integer(raw_anchor["sample_rate"], "anchor sample_rate", 1) != 16000:
                    _invalid(f"Anchor sample_rate conflict at {i}")
                if "global_sample" in raw_anchor and _integer(raw_anchor["global_sample"], "global_sample") != round(a["time"] * 16000):
                    _invalid(f"Anchor global_sample conflict at {i}")
                if "local_time_seconds" in raw_anchor and not math.isclose(
                    _finite(raw_anchor["local_time_seconds"], "local_time_seconds"), a["time"] - start,
                    rel_tol=0, abs_tol=1e-9):
                    _invalid(f"Anchor local_time conflict at {i}")
                if a["char"] != target_text[i]:
                    _invalid(f"Character mismatch at index {i}")
                if not start <= a["time"] < end:
                    _invalid(f"Anchor {i} outside diagnostic window")
                if i and (a["frame"] <= anchors[i-1]["frame"] or a["time"] <= anchors[i-1]["time"]):
                    _invalid(f"Non-increasing anchor sequence at {i}")
            originals = {str(jp): raw_json}
            if csv_path:
                cp = self._path(csv_path)
                raw_csv = _read(cp)
                rows = _csv_rows(raw_csv)
                if len(rows) != len(anchors):
                    _invalid("Cross-source validation failed: anchor count mismatch")
                conflicts = [f"Anchor {i}: {key} mismatch" for i, (a, b) in enumerate(zip(anchors, rows))
                             for key in a if a[key] != b[key]]
                if conflicts:
                    raise EvidenceError("INVALID", "Cross-source validation failed", conflicts)
                originals[str(cp)] = raw_csv
            gp = self._path(generator_path) if generator_path else jp.parent / "run_round24.py"
            lp = self._path(run_log_path) if run_log_path else jp.parent / "run_log.txt"
            raw_script, raw_log = _read(gp), _read(lp)
            recording, script_start, script_end, script_target, script_source = _script_context(raw_script, gp)
            if self._path(source_audio) != recording:
                _invalid("Manifest recording path conflicts with generator path")
            # Basename-only JSON is not sufficient by itself: compare it
            # against the independently resolved generator path above.
            if Path(original_source).name == original_source:
                if original_source != recording.name:
                    _invalid("JSON source conflicts with generator recording")
            elif self._path(original_source) != recording:
                _invalid("JSON source conflicts with generator recording")
            if original_source != script_source:
                _invalid("JSON source conflicts with generator results declaration")
            if script_target != target_text:
                _invalid("Generator target conflicts with requested target")
            if not (math.isclose(start, script_start, rel_tol=0, abs_tol=1e-9)
                    and math.isclose(end, script_end, rel_tol=0, abs_tol=1e-9)):
                _invalid("JSON window conflicts with generator window")
            n, frames, frame_duration, frame_basis, pcm_basis, total = _log_context(raw_log, start, end, anchors)
            originals[str(gp)] = raw_script
            originals[str(lp)] = raw_log
            evidence_paths = list(originals)
            provenance = {
                "source_audio": str(recording), "json_recorded_source": original_source,
                "recording_basis": "generator_path_resolved_from_script_directory_matches_manifest",
                "historical_cwd_recorded": False, "historical_audio_digest_verified": False,
                "source_file_exists": recording.is_file(),
                "validation_scope": "historical_metadata_only",
                "diagnostic_samples": n, "diagnostic_samples_basis": pcm_basis,
                "total_pcm_samples": total,
                "ctc_frames": frames, "ctc_frames_basis": frame_basis,
                "frame_duration_seconds": frame_duration,
                "evidence_sha256": {p: hashlib.sha256(b).hexdigest() for p, b in originals.items()},
            }
            context = CoordinateContext(start, end, 16000, frame_duration, frame_basis)
            standardized = dict(source=str(recording), sample_rate=16000,
                diagnostic_window=dict(start=start, end=end), char_alignments=anchors,
                target_text=target_text, provenance=provenance)
            if self.output_dir is not None:
                self.output_dir.mkdir(parents=True, exist_ok=True)
            out = Path(tempfile.mkdtemp(prefix="round27a_adapter_", dir=self.output_dir))
            path = out / "standardized_evidence.json"
            path.write_text(json.dumps(standardized, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
            result = self.loader.load_evidence_for_sample(dict(sample_id=sample_id,
                target_text=target_text, source_audio=str(recording), evidence_paths=[str(path)]))
            status = AdapterStatus(result.status.status, result.status.reason, result.status.conflicts)
            if status.status != "OK":
                return HistoricalEvidenceResult(sample_id, target_text, status, [], evidence_paths,
                    frame_duration, context, path, result, provenance=provenance)
            per_anchor = []
            for i, (a, validated) in enumerate(zip(anchors, result.anchors)):
                validated.evidence_sources = list(dict.fromkeys([*validated.evidence_sources, *evidence_paths]))
                per_anchor.append(dict(target_index=i, token=validated.token, token_id=a["token_id"],
                    frame_index=validated.frame_index, probability=validated.probability,
                    local_time_seconds=validated.local_time_seconds,
                    global_time_seconds=validated.global_time_seconds,
                    global_sample=validated.global_sample, sample_rate=validated.sample_rate,
                    evidence_sources=list(validated.evidence_sources)))
            return HistoricalEvidenceResult(sample_id, target_text, status, result.anchors,
                evidence_paths, frame_duration, context, path, result, per_anchor, provenance)
        except EvidenceError as exc:
            return reject(exc.status, str(exc), exc.conflicts)
        except OSError as exc:
            return reject("BLOCKED", str(exc))
        except (ValueError, TypeError, KeyError, SyntaxError, OverflowError, csv.Error) as exc:
            return reject("INVALID", str(exc))
