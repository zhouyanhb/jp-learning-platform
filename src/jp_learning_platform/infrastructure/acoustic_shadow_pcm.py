"""Integer-sample PCM access for the read-only acoustic Shadow Observer.

Coordinate contract (Round 27): every position is an integer sample index into
one specific audio file at one specific sample rate. Time values are converted
to samples exactly once, at the boundary, and the conversion is recorded. Raw
video time, normalized audio time, and local window time are never mixed: a
window is expressed as ``[start_sample, end_sample_exclusive)`` in the file the
observer resolved, and the observer states which file that was.

The reader decodes the file once per run and slices float32 mono windows out of
it. It never re-decodes per candidate and never writes to the file.
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import numpy as np

SHADOW_PCM_SAMPLE_RATE = 16_000
SHADOW_PCM_DTYPE = "<f4"
SHADOW_PCM_CHANNELS = 1
SHADOW_PCM_SAMPLE_WIDTH_BYTES = 2


class AcousticShadowPcmError(RuntimeError):
    """Raised when the observer cannot obtain validated PCM evidence."""


@dataclass(frozen=True, slots=True)
class PcmFileEvidence:
    """Identity of the audio file the observer actually read."""

    path: str
    sha256: str
    sample_rate: int
    channels: int
    sample_width_bytes: int
    total_samples: int
    duration_seconds: float

    def describe(self) -> dict[str, object]:
        return {
            "path": self.path,
            "sha256": self.sha256,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "sample_width_bytes": self.sample_width_bytes,
            "total_samples": self.total_samples,
            "duration_seconds": self.duration_seconds,
        }


@dataclass(slots=True)
class PcmWindow:
    """One validated float32 mono window in global sample coordinates."""

    global_start_sample: int
    global_end_sample_exclusive: int
    samples: np.ndarray

    @property
    def duration_samples(self) -> int:
        return self.global_end_sample_exclusive - self.global_start_sample

    def local_to_global(self, local_sample: int) -> int:
        return self.global_start_sample + int(local_sample)


class PcmEvidenceReader:
    """Decode one audio file once and hand out float32 mono windows."""

    def __init__(self) -> None:
        self._cache: dict[str, tuple[PcmFileEvidence, np.ndarray]] = {}
        self.decode_count = 0

    def read(self, source_path: Path) -> PcmWindow | None:
        """Return the whole file as one window, or ``None`` if it is not readable.

        Returning ``None`` rather than raising lets the caller record a BLOCKED
        result with a reason instead of failing the run.
        """
        path = Path(source_path)
        key = str(path)
        cached = self._cache.get(key)
        if cached is not None:
            evidence, samples = cached
            return PcmWindow(0, evidence.total_samples, samples)

        try:
            evidence, samples = self._decode(path)
        except (OSError, wave.Error, ValueError, AcousticShadowPcmError):
            return None

        self._cache[key] = (evidence, samples)
        return PcmWindow(0, evidence.total_samples, samples)

    def decode_count_for(self, source_path: Path) -> int:
        return 1 if str(Path(source_path)) in self._cache else 0

    def _decode(self, source_path: Path) -> tuple[PcmFileEvidence, np.ndarray]:
        digest = sha256()
        with source_path.open("rb") as handle:
            while chunk := handle.read(1 << 20):
                digest.update(chunk)

        with wave.open(str(source_path), "rb") as handle:
            sample_rate = handle.getframerate()
            channels = handle.getnchannels()
            sample_width = handle.getsampwidth()
            frame_count = handle.getnframes()
            raw = handle.readframes(frame_count)

        if sample_rate <= 0:
            raise AcousticShadowPcmError("Sample rate must be positive.")
        if channels <= 0:
            raise AcousticShadowPcmError("Channel count must be positive.")
        if sample_width != SHADOW_PCM_SAMPLE_WIDTH_BYTES:
            raise AcousticShadowPcmError(
                "Expected 16-bit PCM, got "
                f"{sample_width * 8}-bit (width={sample_width})."
            )
        if frame_count <= 0:
            raise AcousticShadowPcmError("Audio file contains no frames.")

        interleaved = np.frombuffer(raw, dtype="<i2")
        if channels == SHADOW_PCM_CHANNELS:
            mono = interleaved
        else:
            usable = (len(interleaved) // channels) * channels
            mono = interleaved[:usable].reshape(-1, channels)[:, 0]

        # int16 -> float32 normalized to [-1, 1); no resampling is performed, so
        # a file at any rate keeps its own integer sample coordinates.
        samples = (mono.astype(np.float32) / 32768.0).astype(np.float32)

        evidence = PcmFileEvidence(
            path=str(source_path),
            sha256=digest.hexdigest(),
            sample_rate=sample_rate,
            channels=channels,
            sample_width_bytes=sample_width,
            total_samples=int(len(samples)),
            duration_seconds=float(len(samples)) / float(sample_rate),
        )
        self.decode_count += 1
        return evidence, samples

    def window(
        self,
        source_path: Path,
        *,
        start_sample: int,
        end_sample_exclusive: int,
    ) -> PcmWindow | None:
        """Slice ``[start, end)`` in global sample coordinates."""
        if not isinstance(start_sample, int) or not isinstance(end_sample_exclusive, int):
            raise AcousticShadowPcmError("Sample coordinates must be Python integers.")
        if start_sample < 0 or end_sample_exclusive <= start_sample:
            raise AcousticShadowPcmError("Window range must be non-empty and non-negative.")

        full = self.read(source_path)
        if full is None:
            return None

        end = min(end_sample_exclusive, full.global_end_sample_exclusive)
        start = min(start_sample, end)
        if start >= end:
            return None
        return PcmWindow(
            global_start_sample=start,
            global_end_sample_exclusive=end,
            samples=full.samples[start:end],
        )

    def window_sha256(self, window: PcmWindow) -> str:
        return sha256(window.samples.tobytes()).hexdigest()

    def evidence_for(self, source_path: Path) -> PcmFileEvidence | None:
        cached = self._cache.get(str(Path(source_path)))
        return cached[0] if cached is not None else None


__all__ = [
    "AcousticShadowPcmError",
    "PcmEvidenceReader",
    "PcmFileEvidence",
    "PcmWindow",
    "SHADOW_PCM_CHANNELS",
    "SHADOW_PCM_DTYPE",
    "SHADOW_PCM_SAMPLE_RATE",
    "SHADOW_PCM_SAMPLE_WIDTH_BYTES",
]
