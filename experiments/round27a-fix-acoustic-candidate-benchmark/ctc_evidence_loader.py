"""Round 27A Fix-2B: CTC Evidence Loader with strict coordinate and validation contracts.

Provides unified CTC evidence loading and validation for Round 25 benchmark samples.
Supports multiple evidence formats: results.txt, results.json, ctc_alignment.csv.

Coordinate Contract:
- All historical evidence files store GLOBAL time (absolute time from start of full audio)
- Frame indices are LOCAL (within the diagnostic window)
- Relationship: global_time = window_start + frame * frame_duration
- To get local_time: local_time = frame * frame_duration (time relative to window start)
"""

import csv
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple, Set


@dataclass
class CTCEvidenceAnchor:
    """Represents a single CTC alignment anchor point."""
    target_index: int
    token: str
    frame_index: Optional[int]
    probability: Optional[float]
    local_time_seconds: Optional[float]
    global_time_seconds: Optional[float]
    global_sample: Optional[int]
    sample_rate: Optional[int]
    source_audio: Optional[str]
    evidence_path: str
    evidence_sources: List[str] = field(default_factory=list)


@dataclass
class CTCLoadStatus:
    """Status result for CTC evidence loading."""
    status: str  # "OK", "BLOCKED", "INVALID"
    reason: Optional[str] = None
    conflicts: Optional[List[str]] = None


@dataclass
class CTCEvidenceResult:
    """Result of loading CTC evidence for a sample."""
    sample_id: str
    target_text: str
    ctc_target: Optional[str]
    status: CTCLoadStatus
    anchors: List[CTCEvidenceAnchor]
    evidence_paths: List[str]


@dataclass
class CoordinateContext:
    """Context for coordinate conversion and validation."""
    window_start: Optional[float]
    window_end: Optional[float]
    sample_rate: Optional[int]
    frame_duration: Optional[float]
    coordinate_basis: Optional[str]


class CTCEvidenceLoader:
    """Loader for CTC alignment evidence from various formats."""
    
    def __init__(self, base_path: str = "."):
        self.base_path = Path(base_path)
        self.manifest_path = self.base_path / "experiments/round25-local-realignment-benchmark/benchmark_manifest_v2.json"
    
    def load_manifest(self) -> Dict[str, Any]:
        """Load benchmark manifest."""
        if not self.manifest_path.exists():
            raise FileNotFoundError(f"Manifest not found: {self.manifest_path}")
        
        with open(self.manifest_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    def load_all_samples(self) -> List[CTCEvidenceResult]:
        """Load CTC evidence for all samples in the manifest."""
        manifest = self.load_manifest()
        samples = manifest.get('samples', [])
        
        results = []
        for sample in samples:
            result = self.load_evidence_for_sample(sample)
            results.append(result)
        
        return results
    
    def load_evidence_for_sample(self, sample: Dict[str, Any]) -> CTCEvidenceResult:
        """Load CTC evidence for a single sample.
        
        Execution order:
        1. Parse each source file independently
        2. Validate each source independently (source identity, coordinate context, anchor types)
        3. Check source-level conflicts (source audio, sample rate, window)
        4. Merge consistent evidence
        5. Validate final merged sequence
        """
        sample_id = sample.get('sample_id', 'unknown')
        target_text = sample.get('target_text', '')
        ctc_target = sample.get('ctc_target_text')
        evidence_paths = sample.get('evidence_paths', [])
        source_audio = sample.get('source_audio')
        
        def reject(status, reason):
            return CTCEvidenceResult(
                sample_id, target_text, ctc_target,
                CTCLoadStatus(status, reason), [], evidence_paths
            )

        if target_text is None or target_text == "":
            return reject("BLOCKED", "Missing target_text")
        if not isinstance(target_text, str) or (ctc_target is not None and not isinstance(ctc_target, str)):
            return reject("INVALID", "Invalid target text")
        if source_audio is None or source_audio == "":
            return reject("BLOCKED", "Missing manifest source_audio")
        if not isinstance(source_audio, str) or not source_audio.strip():
            return reject("INVALID", "Invalid manifest source_audio")
        if not isinstance(evidence_paths, list) or any(not isinstance(p, str) or not p.strip() for p in evidence_paths):
            return reject("INVALID", "Invalid evidence_paths")

        parsed_sources: List[Tuple[Path, List[CTCEvidenceAnchor], CoordinateContext]] = []
        load_errors = []
        invalid_errors = []
        
        for evidence_path in evidence_paths:
            full_path = self.base_path / evidence_path
            
            if not full_path.exists():
                load_errors.append(f"Evidence file not found: {evidence_path}")
                continue
            
            try:
                loaded_anchors = self._load_evidence_file(full_path, sample_id, source_audio)
                coord_ctx = self._extract_coord_context_from_file(full_path)
                if not loaded_anchors and full_path.suffix.lower() == ".json":
                    with full_path.open(encoding="utf-8") as f:
                        raw = json.load(f)
                    if isinstance(raw, dict) and ("char_alignments" in raw or "ctc_anchor" in raw):
                        load_errors.append(f"No anchors in declared evidence: {evidence_path}")
                parsed_sources.append((full_path, loaded_anchors, coord_ctx))
            except OSError as e:
                load_errors.append(f"Error reading {evidence_path}: {e}")
            except (ValueError, TypeError, AttributeError, KeyError, OverflowError) as e:
                invalid_errors.append(f"Invalid evidence {evidence_path}: {e}")

        if invalid_errors:
            return reject("INVALID", "; ".join(invalid_errors + load_errors))
        
        if load_errors:
            return CTCEvidenceResult(
                sample_id=sample_id,
                target_text=target_text,
                ctc_target=ctc_target,
                status=CTCLoadStatus(status="BLOCKED", reason="; ".join(load_errors)),
                anchors=[],
                evidence_paths=evidence_paths
            )
        
        if not parsed_sources:
            return CTCEvidenceResult(
                sample_id=sample_id,
                target_text=target_text,
                ctc_target=ctc_target,
                status=CTCLoadStatus(status="BLOCKED", reason="No evidence files loaded"),
                anchors=[],
                evidence_paths=evidence_paths
            )
        
        per_source_validation = self._validate_sources_independently(
            parsed_sources, source_audio, target_text, ctc_target
        )
        if per_source_validation.status != "OK":
            return CTCEvidenceResult(
                sample_id=sample_id,
                target_text=target_text,
                ctc_target=ctc_target,
                status=per_source_validation,
                anchors=[],
                evidence_paths=evidence_paths
            )
        
        source_conflict = self._check_source_conflicts(parsed_sources)
        if source_conflict:
            return CTCEvidenceResult(
                sample_id=sample_id,
                target_text=target_text,
                ctc_target=ctc_target,
                status=CTCLoadStatus(status="INVALID", reason=source_conflict),
                anchors=[],
                evidence_paths=evidence_paths
            )
        
        anchors_by_source: Dict[str, List[CTCEvidenceAnchor]] = {}
        for full_path, anchors, coord_ctx in parsed_sources:
            anchors_by_source[str(full_path)] = anchors
        
        merged_anchors, conflicts = self._merge_consistent_evidence(anchors_by_source)
        
        if conflicts:
            return CTCEvidenceResult(
                sample_id=sample_id,
                target_text=target_text,
                ctc_target=ctc_target,
                status=CTCLoadStatus(status="INVALID", reason="Evidence conflicts detected", conflicts=conflicts),
                anchors=merged_anchors,
                evidence_paths=evidence_paths
            )
        
        coord_contexts = [ctx for _, anchors, ctx in parsed_sources if anchors and ctx is not None]
        validation_result = self._validate_anchors(merged_anchors, target_text, ctc_target, source_audio, coord_contexts)
        if validation_result.status != "OK":
            return CTCEvidenceResult(
                sample_id=sample_id,
                target_text=target_text,
                ctc_target=ctc_target,
                status=validation_result,
                anchors=merged_anchors,
                evidence_paths=evidence_paths
            )
        
        return CTCEvidenceResult(
            sample_id=sample_id,
            target_text=target_text,
            ctc_target=ctc_target,
            status=CTCLoadStatus(status="OK"),
            anchors=merged_anchors,
            evidence_paths=evidence_paths
        )
    
    def _merge_consistent_evidence(
        self, 
        anchors_by_source: Dict[str, List[CTCEvidenceAnchor]]
    ) -> Tuple[List[CTCEvidenceAnchor], List[str]]:
        """Merge consistent evidence from multiple sources, detect conflicts."""
        if len(anchors_by_source) == 1:
            source_path = list(anchors_by_source.keys())[0]
            anchors = anchors_by_source[source_path]
            for anchor in anchors:
                anchor.evidence_sources = [source_path]
            return anchors, []
        
        all_anchors = []
        for source_path, anchors in anchors_by_source.items():
            for anchor in anchors:
                anchor.evidence_sources = [source_path]
            all_anchors.extend(anchors)
        
        target_indices: Dict[int, List[CTCEvidenceAnchor]] = {}
        for anchor in all_anchors:
            if anchor.target_index not in target_indices:
                target_indices[anchor.target_index] = []
            target_indices[anchor.target_index].append(anchor)
        
        merged = []
        conflicts = []
        
        for target_idx in sorted(target_indices.keys()):
            anchors_at_idx = target_indices[target_idx]
            
            tokens = set(a.token for a in anchors_at_idx)
            if len(tokens) > 1:
                conflicts.append(f"target_index {target_idx}: token mismatch {tokens}")
                continue
            
            consistent_group = []
            for anchor in anchors_at_idx:
                is_duplicate = False
                for existing in consistent_group:
                    if (existing.frame_index == anchor.frame_index and
                        existing.probability == anchor.probability and
                        existing.global_time_seconds == anchor.global_time_seconds):
                        existing.evidence_sources.extend(anchor.evidence_sources)
                        is_duplicate = True
                        break
                if not is_duplicate:
                    consistent_group.append(anchor)
            
            if len(consistent_group) > 1:
                frame_values = set(a.frame_index for a in consistent_group if a.frame_index is not None)
                prob_values = set(a.probability for a in consistent_group if a.probability is not None)
                time_values = set(a.global_time_seconds for a in consistent_group if a.global_time_seconds is not None)
                
                if len(frame_values) > 1 or len(prob_values) > 1 or len(time_values) > 1:
                    conflicts.append(f"target_index {target_idx}: conflicting anchor values")
                    continue
            
            if consistent_group:
                merged.append(consistent_group[0])
        
        return merged, conflicts
    
    def _validate_sources_independently(
        self,
        parsed_sources: List[Tuple[Path, List[CTCEvidenceAnchor], Optional[CoordinateContext]]],
        expected_source_audio: Optional[str],
        target_text: str,
        ctc_target: Optional[str],
    ) -> CTCLoadStatus:
        """Require each anchor-bearing source to pass the complete contract before merge."""
        problems = []
        for full_path, anchors, ctx in parsed_sources:
            if not anchors:
                # An empty/unsupported artifact cannot contribute evidence.
                continue
            def check():
                if ctx is None:
                    return CTCLoadStatus("BLOCKED", "Missing coordinate context")
                if ctx.window_start is None or ctx.window_end is None:
                    return CTCLoadStatus("BLOCKED", "Missing diagnostic_window bound")
                if not all(type(v) in (int, float) and math.isfinite(v)
                           for v in (ctx.window_start, ctx.window_end)):
                    return CTCLoadStatus("INVALID", "Invalid diagnostic_window bound")
                if not 0 <= ctx.window_start < ctx.window_end:
                    return CTCLoadStatus("INVALID", "Invalid diagnostic_window interval")
                if ctx.sample_rate is None:
                    return CTCLoadStatus("BLOCKED", "Missing sample_rate")
                if type(ctx.sample_rate) is not int or ctx.sample_rate != 16000:
                    return CTCLoadStatus("INVALID", "Expected integer 16000 Hz coordinate rate")
                for i, anchor in enumerate(anchors):
                    if type(anchor.target_index) is not int or anchor.target_index != i:
                        return CTCLoadStatus("INVALID", f"Invalid target_index at {i}")
                    for name in ("probability", "global_time_seconds", "local_time_seconds"):
                        value = getattr(anchor, name)
                        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                            return CTCLoadStatus("INVALID", f"Invalid {name} at {i}")
                    if anchor.frame_index is not None and (type(anchor.frame_index) is not int or anchor.frame_index < 0):
                        return CTCLoadStatus("INVALID", f"Invalid frame_index at {i}")
                    if anchor.source_audio is None or anchor.source_audio == "":
                        return CTCLoadStatus("BLOCKED", f"Missing source_audio at {i}")
                    if not isinstance(anchor.source_audio, str) or not anchor.source_audio.strip():
                        return CTCLoadStatus("INVALID", f"Invalid source_audio at {i}")
                    if anchor.global_time_seconds is not None:
                        t = anchor.global_time_seconds
                        if not ctx.window_start <= t < ctx.window_end:
                            return CTCLoadStatus("INVALID", f"Anchor {i} outside diagnostic window")
                        if anchor.frame_index == 0 and t != ctx.window_start:
                            return CTCLoadStatus("INVALID", f"Frame zero inconsistent with window origin at {i}")
                        if anchor.global_sample is not None and (
                            type(anchor.global_sample) is not int
                            or anchor.global_sample != round(t * ctx.sample_rate)
                            or not math.ceil(ctx.window_start * ctx.sample_rate)
                                   <= anchor.global_sample < math.ceil(ctx.window_end * ctx.sample_rate)
                        ):
                            return CTCLoadStatus("INVALID", f"Invalid global_sample at {i}")
                return self._validate_anchors(anchors, target_text, ctc_target,
                                              expected_source_audio, [ctx])
            status = check()
            if status.status != "OK":
                problems.append((status.status, f"{full_path}: {status.reason}"))
        if problems:
            return CTCLoadStatus(
                "INVALID" if any(st == "INVALID" for st, _ in problems) else "BLOCKED",
                "; ".join(reason for _, reason in problems)
            )
        return CTCLoadStatus("OK")

    def _check_source_conflicts(
        self,
        parsed_sources: List[Tuple[Path, List[CTCEvidenceAnchor], Optional[CoordinateContext]]]
    ) -> Optional[str]:
        """Check for conflicts across sources before merging.
        
        Returns None if no conflicts, otherwise a conflict description string.
        """
        if len(parsed_sources) <= 1:
            return None
        
        source_audios = set()
        sample_rates = set()
        windows = set()
        
        for full_path, anchors, coord_ctx in parsed_sources:
            if not anchors:
                continue
            for anchor in anchors:
                if anchor.source_audio is not None:
                    source_audios.add(anchor.source_audio)
                if anchor.sample_rate is not None:
                    sample_rates.add(anchor.sample_rate)
            
            if coord_ctx is not None:
                if coord_ctx.window_start is not None and coord_ctx.window_end is not None:
                    windows.add((coord_ctx.window_start, coord_ctx.window_end))
        
        if len(source_audios) > 1:
            return f"Source audio conflict: multiple source audios found: {sorted(source_audios)}"
        
        if len(sample_rates) > 1:
            return f"Sample rate conflict: multiple sample rates found: {sorted(sample_rates)}"
        
        if len(windows) > 1:
            return f"Diagnostic window conflict: multiple windows found: {sorted(windows)}"
        
        return None
    
    def _extract_coord_context_from_file(self, file_path: Path) -> Optional[CoordinateContext]:
        """Extract coordinate context from an evidence file for validation."""
        try:
            if file_path.suffix.lower() == '.json':
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                return self._extract_coordinate_context(data, file_path)
        except Exception:
            pass
        return None
    
    def _load_evidence_file(
        self, 
        file_path: Path, 
        sample_id: str,
        expected_source_audio: Optional[str] = None
    ) -> List[CTCEvidenceAnchor]:
        """Load anchors from a specific evidence file."""
        suffix = file_path.suffix.lower()
        filename = file_path.name.lower()
        
        if suffix == '.json':
            return self._load_json_evidence(file_path, sample_id, expected_source_audio)
        elif suffix == '.txt':
            return self._load_txt_evidence(file_path, sample_id, expected_source_audio)
        elif suffix == '.csv':
            if 'ctc_alignment' in filename or 'ctc_probs' in filename:
                return self._load_csv_evidence(file_path, sample_id, expected_source_audio)
            else:
                return []
        else:
            raise ValueError(f"Unsupported evidence format: {suffix}")
    
    def _load_json_evidence(
        self, 
        file_path: Path, 
        sample_id: str,
        expected_source_audio: Optional[str] = None
    ) -> List[CTCEvidenceAnchor]:
        """Load CTC evidence from JSON file."""
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if not isinstance(data, dict):
            raise ValueError("JSON evidence must be an object")
        if "char_alignments" in data and not isinstance(data["char_alignments"], list):
            raise ValueError("char_alignments must be a list")
        if "char_alignments" in data and "ctc_anchor" in data:
            raise ValueError("Ambiguous anchor schemas in one file")
        coord_context = self._extract_coordinate_context(data, file_path)
        anchors = []
        
        if 'char_alignments' in data:
            for i, char_align in enumerate(data['char_alignments']):
                anchor = self._parse_anchor_from_dict(
                    char_align, 
                    i, 
                    coord_context, 
                    data.get('source'),
                    str(file_path),
                    expected_source_audio
                )
                if anchor:
                    anchors.append(anchor)
        
        elif 'ctc_anchor' in data:
            ctc_anchor = data['ctc_anchor']
            anchor = self._parse_anchor_from_dict(
                ctc_anchor,
                0,
                coord_context,
                data.get('source'),
                str(file_path),
                expected_source_audio
            )
            if anchor:
                anchors.append(anchor)
        
        return anchors
    
    def _extract_coordinate_context(self, data: Dict[str, Any], file_path: Path) -> CoordinateContext:
        """Extract coordinate conversion context from evidence data."""
        window_start = None
        window_end = None
        frame_duration = None
        
        if 'diagnostic_window' in data:
            window_start = data['diagnostic_window'].get('start')
            window_end = data['diagnostic_window'].get('end')
        
        sample_rate = data.get('sample_rate', 16000)
        for name, value in (("window_start", window_start), ("window_end", window_end)):
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError(f"Invalid {name}")
        if sample_rate is not None and (type(sample_rate) is not int or sample_rate <= 0):
            raise ValueError("Invalid sample_rate")
        
        return CoordinateContext(
            window_start=window_start,
            window_end=window_end,
            sample_rate=sample_rate,
            frame_duration=frame_duration,
            coordinate_basis="global_time_from_evidence_generation"
        )
    
    def _parse_anchor_from_dict(
        self,
        data: Dict[str, Any],
        target_index: int,
        coord_context: CoordinateContext,
        source_audio: Optional[str],
        evidence_path: str,
        expected_source_audio: Optional[str]
    ) -> Optional[CTCEvidenceAnchor]:
        """Parse a single anchor from dictionary data."""
        if not isinstance(data, dict):
            raise ValueError('Anchor must be an object')
        token = data.get('char', '')
        frame_index = data.get('frame')
        probability = data.get('probability')
        global_time = data.get('time')
        
        if frame_index is not None and (type(frame_index) is not int or frame_index < 0):
            raise ValueError("Invalid frame_index")
        for name, value in (("probability", probability), ("time", global_time)):
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError(f"Invalid {name}")
        if probability is not None and not 0 <= probability <= 1:
            raise ValueError("Probability out of range")
        if global_time is not None and global_time < 0:
            raise ValueError("Negative global time")
        if "target_index" in data and (type(data["target_index"]) is not int or data["target_index"] != target_index):
            raise ValueError("Invalid target_index")
        local_time = None
        global_sample = None
        if global_time is not None and coord_context.window_start is not None:
            local_time = global_time - coord_context.window_start
        if global_time is not None and coord_context.sample_rate is not None:
            global_sample = round(global_time * coord_context.sample_rate)
        if "global_sample" in data:
            supplied = data["global_sample"]
            if type(supplied) is not int or supplied < 0 or (global_sample is not None and supplied != global_sample):
                raise ValueError("Inconsistent global_sample")
        if "local_time_seconds" in data:
            supplied = data["local_time_seconds"]
            if type(supplied) not in (int, float) or not math.isfinite(supplied) or (local_time is not None and not math.isclose(supplied, local_time, rel_tol=0, abs_tol=1e-9)):
                raise ValueError("Inconsistent local_time_seconds")

        return CTCEvidenceAnchor(
            target_index=target_index,
            token=token,
            frame_index=frame_index,
            probability=probability,
            local_time_seconds=local_time,
            global_time_seconds=global_time,
            global_sample=global_sample,
            sample_rate=coord_context.sample_rate,
            source_audio=source_audio,
            evidence_path=evidence_path,
            evidence_sources=[evidence_path]
        )
    
    def _load_txt_evidence(
        self, 
        file_path: Path, 
        sample_id: str,
        expected_source_audio: Optional[str] = None
    ) -> List[CTCEvidenceAnchor]:
        """Load CTC evidence from text file."""
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        anchors = []
        
        # Priority 1: Look for explicit "CTC Anchor (X):" section (most specific)
        # Pattern: CTC Anchor (char):\n  Frame: Y\n  Time: Zs\n  Probability: P
        explicit_anchor_pattern = r"CTC Anchor \(([^)]+)\):\s*\n\s*Frame:\s*(\d+)\s*\n\s*Time:\s*([\d.]+)s\s*\n\s*Probability:\s*([\d.]+)"
        explicit_matches = re.finditer(explicit_anchor_pattern, content, re.MULTILINE | re.DOTALL)
        
        for i, match in enumerate(explicit_matches):
            token = match.group(1).strip()
            frame_index = int(match.group(2))
            global_time = float(match.group(3))
            probability = float(match.group(4))
            
            anchor = CTCEvidenceAnchor(
                target_index=i,
                token=token,
                frame_index=frame_index,
                probability=probability,
                local_time_seconds=None,
                global_time_seconds=global_time,
                global_sample=None,
                sample_rate=16000,
                source_audio=None,
                evidence_path=str(file_path),
                evidence_sources=[str(file_path)]
            )
            anchors.append(anchor)
        
        # If we found explicit anchors, return them (don't fall through to generic patterns)
        if anchors:
            return anchors
        
        # Priority 2: Look for generic patterns
        # Pattern 1: Round 19B/24 format - Character: X\n  Frame: Y\n  Time: Zs\n  Probability: P
        pattern1 = r"Character:\s*([^\n]+)\s*\n\s*Frame:\s*(\d+)\s*\n\s*Time:\s*([\d.]+)s\s*\n\s*Probability:\s*([\d.]+)"
        
        # Pattern 2: Round 20/21 format - Character 'X':\n    Peak frame: Y\n    Peak time: Zs\n    Peak probability: P
        pattern2 = r"Character '([^']+)':\s*\n\s*Peak frame:\s*(\d+)\s*\n\s*Peak time:\s*([\d.]+)s\s*\n\s*Peak probability:\s*([\d.]+)"
        
        # Pattern 3: Alternative Round 20/21 format - Character 'X': Frame: Y, Time: Zs, Probability: P
        pattern3 = r"Character '([^']+)':\s*\n?\s*Frame:\s*(\d+),?\s*\n?\s*Time:\s*([\d.]+)s,?\s*\n?\s*Probability:\s*([\d.]+)"
        
        for pattern in [pattern1, pattern2, pattern3]:
            matches = re.finditer(pattern, content, re.MULTILINE | re.DOTALL)
            for i, match in enumerate(matches):
                token = match.group(1).strip()
                frame_index = int(match.group(2))
                global_time = float(match.group(3))
                probability = float(match.group(4))
                
                anchor = CTCEvidenceAnchor(
                    target_index=i,
                    token=token,
                    frame_index=frame_index,
                    probability=probability,
                    local_time_seconds=None,
                    global_time_seconds=global_time,
                    global_sample=None,
                    sample_rate=16000,
                    source_audio=None,
                    evidence_path=str(file_path),
                    evidence_sources=[str(file_path)]
                )
                anchors.append(anchor)
        
        return anchors
    
    def _load_csv_evidence(
        self, 
        file_path: Path, 
        sample_id: str,
        expected_source_audio: Optional[str] = None
    ) -> List[CTCEvidenceAnchor]:
        """Load CTC evidence from CSV file."""
        anchors = []
        
        with open(file_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            
            for i, row in enumerate(reader):
                token = row.get('char', '')
                
                try:
                    frame_index = int(row['frame']) if row.get('frame') else None
                    if frame_index is not None and isinstance(frame_index, bool):
                        continue
                except (ValueError, TypeError):
                    frame_index = None
                
                try:
                    probability = float(row['probability']) if row.get('probability') else None
                    if probability is not None and (math.isnan(probability) or math.isinf(probability)):
                        probability = None
                except (ValueError, TypeError):
                    probability = None
                
                try:
                    global_time = float(row['time']) if row.get('time') else None
                    if global_time is not None and (math.isnan(global_time) or math.isinf(global_time)):
                        global_time = None
                except (ValueError, TypeError):
                    global_time = None
                
                local_time = None
                global_sample = None
                sample_rate = 16000
                
                anchor = CTCEvidenceAnchor(
                    target_index=i,
                    token=token,
                    frame_index=frame_index,
                    probability=probability,
                    local_time_seconds=local_time,
                    global_time_seconds=global_time,
                    global_sample=global_sample,
                    sample_rate=sample_rate,
                    source_audio=None,
                    evidence_path=str(file_path),
                    evidence_sources=[str(file_path)]
                )
                anchors.append(anchor)
        
        return anchors
    
    def _validate_anchors(
        self, 
        anchors: List[CTCEvidenceAnchor], 
        target_text: str, 
        ctc_target: Optional[str],
        source_audio: Optional[str],
        coord_contexts: Optional[List[CoordinateContext]] = None
    ) -> CTCLoadStatus:
        """Validate loaded anchors against target and CTC target."""
        if not anchors:
            return CTCLoadStatus(status="BLOCKED", reason="No anchors loaded")
        
        validation_target = ctc_target if ctc_target else target_text
        
        if len(anchors) != len(validation_target):
            return CTCLoadStatus(
                status="INVALID",
                reason=f"Anchor count mismatch: expected {len(validation_target)}, got {len(anchors)}"
            )
        
        for i, anchor in enumerate(anchors):
            if i >= len(validation_target):
                break
            
            expected_token = validation_target[i]
            if anchor.token != expected_token:
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Character mismatch at index {i}: expected '{expected_token}', got '{anchor.token}'"
                )
        
        for i, anchor in enumerate(anchors):
            if anchor.frame_index is None:
                return CTCLoadStatus(
                    status="BLOCKED",
                    reason=f"Anchor {i}: missing required field frame_index"
                )
            if isinstance(anchor.frame_index, bool):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: frame_index is bool, expected int"
                )
            if not isinstance(anchor.frame_index, int):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: frame_index is {type(anchor.frame_index).__name__}, expected int"
                )
            if anchor.frame_index < 0:
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: negative frame_index {anchor.frame_index}"
                )
            
            if anchor.probability is None:
                return CTCLoadStatus(
                    status="BLOCKED",
                    reason=f"Anchor {i}: missing required field probability"
                )
            if math.isnan(anchor.probability):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: probability is NaN"
                )
            if math.isinf(anchor.probability):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: probability is Inf"
                )
            if not (0 <= anchor.probability <= 1):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: probability {anchor.probability} out of range [0, 1]"
                )
            
            if anchor.local_time_seconds is None:
                return CTCLoadStatus(
                    status="BLOCKED",
                    reason=f"Anchor {i}: missing required field local_time_seconds"
                )
            if math.isnan(anchor.local_time_seconds):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: local_time_seconds is NaN"
                )
            if math.isinf(anchor.local_time_seconds):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: local_time_seconds is Inf"
                )
            
            if anchor.global_time_seconds is None:
                return CTCLoadStatus(
                    status="BLOCKED",
                    reason=f"Anchor {i}: missing required field global_time_seconds"
                )
            if math.isnan(anchor.global_time_seconds):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: global_time_seconds is NaN"
                )
            if math.isinf(anchor.global_time_seconds):
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: global_time_seconds is Inf"
                )
            if anchor.global_time_seconds < 0:
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: negative global_time_seconds {anchor.global_time_seconds}"
                )
            
            if anchor.global_sample is None:
                return CTCLoadStatus(
                    status="BLOCKED",
                    reason=f"Anchor {i}: missing required field global_sample"
                )
            if anchor.global_sample < 0:
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: negative global_sample {anchor.global_sample}"
                )
            
            if anchor.sample_rate is None:
                return CTCLoadStatus(
                    status="BLOCKED",
                    reason=f"Anchor {i}: missing required field sample_rate"
                )
            if anchor.sample_rate <= 0:
                return CTCLoadStatus(
                    status="INVALID",
                    reason=f"Anchor {i}: invalid sample_rate {anchor.sample_rate}"
                )
            
            if anchor.source_audio is None:
                return CTCLoadStatus(
                    status="BLOCKED",
                    reason=f"Anchor {i}: missing required field source_audio"
                )
        
        if coord_contexts:
            for ctx in coord_contexts:
                if ctx.window_start is not None and ctx.window_end is not None:
                    for i, anchor in enumerate(anchors):
                        if anchor.global_time_seconds is not None:
                            if anchor.global_time_seconds < ctx.window_start or anchor.global_time_seconds >= ctx.window_end:
                                return CTCLoadStatus(
                                    status="INVALID",
                                    reason=f"Anchor {i}: global_time {anchor.global_time_seconds} outside diagnostic window [{ctx.window_start}, {ctx.window_end})"
                                )
        
        frame_indices = [a.frame_index for a in anchors if a.frame_index is not None]
        if len(frame_indices) > 1:
            for i in range(len(frame_indices) - 1):
                if frame_indices[i] > frame_indices[i + 1]:
                    return CTCLoadStatus(
                        status="INVALID",
                        reason=f"Frame indices not in ascending order at index {i}"
                    )
        
        global_times = [a.global_time_seconds for a in anchors if a.global_time_seconds is not None]
        if len(global_times) > 1:
            for i in range(len(global_times) - 1):
                if global_times[i] > global_times[i + 1]:
                    return CTCLoadStatus(
                        status="INVALID",
                        reason=f"Global times not in ascending order at index {i}"
                    )
        
        local_times = [a.local_time_seconds for a in anchors if a.local_time_seconds is not None]
        if len(local_times) > 1:
            for i in range(len(local_times) - 1):
                if local_times[i] > local_times[i + 1]:
                    return CTCLoadStatus(
                        status="INVALID",
                        reason=f"Local times not in ascending order at index {i}"
                    )
        
        if source_audio:
            for i, anchor in enumerate(anchors):
                if anchor.source_audio:
                    source_path = Path(source_audio)
                    anchor_path = Path(anchor.source_audio)
                    source_resolved = source_path.resolve() if source_path.is_absolute() else (self.base_path / source_path).resolve()
                    anchor_resolved = anchor_path.resolve() if anchor_path.is_absolute() else (self.base_path / anchor_path).resolve()
                    
                    if source_resolved != anchor_resolved:
                        return CTCLoadStatus(
                            status="INVALID",
                            reason=f"Source audio mismatch at anchor {i}: expected '{source_audio}' (resolved: {source_resolved}), got '{anchor.source_audio}' (resolved: {anchor_resolved})"
                        )
        
        return CTCLoadStatus(status="OK")


def format_evidence_summary(result: CTCEvidenceResult) -> str:
    """Format evidence loading result as a summary string."""
    lines = [
        f"Sample: {result.sample_id}",
        f"Target Text: {result.target_text}",
        f"CTC Target: {result.ctc_target or 'N/A'}",
        f"Status: {result.status.status}",
        f"Anchors: {len(result.anchors)}",
        f"Evidence Paths: {len(result.evidence_paths)}",
    ]
    
    if result.status.reason:
        lines.append(f"Reason: {result.status.reason}")
    
    if result.status.conflicts:
        lines.append(f"Conflicts: {len(result.status.conflicts)}")
        for conflict in result.status.conflicts:
            lines.append(f"  - {conflict}")
    
    if result.anchors:
        lines.append("\nAnchors:")
        for anchor in result.anchors:
            lines.append(f"  [{anchor.target_index}] {anchor.token}")
            lines.append(f"      Frame: {anchor.frame_index}, Prob: {anchor.probability}")
            lines.append(f"      Local Time: {anchor.local_time_seconds}s, Global Time: {anchor.global_time_seconds}s")
            lines.append(f"      Global Sample: {anchor.global_sample}, Sample Rate: {anchor.sample_rate}")
            lines.append(f"      Sources: {', '.join(anchor.evidence_sources)}")
    
    return "\n".join(lines)