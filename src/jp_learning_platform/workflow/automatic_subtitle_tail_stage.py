"""Extend subtitle playback into a sustained low-energy gap."""
from dataclasses import dataclass, replace
import logging
import subprocess

from jp_learning_platform.domain import TimeRange
from jp_learning_platform.workflow.runtime import StageResult
from jp_learning_platform.workflow.reviewed_subtitle_timing_stage import ReviewedSubtitleTimingStage


@dataclass(frozen=True)
class AutomaticSubtitleTailStage:
    reviewed_timing: ReviewedSubtitleTimingStage | None = None
    name: str = "automatic-subtitle-tail"

    def run(self, context):
        import numpy as np

        document = context.document
        subtitles = list(document.subtitles)
        decisions = []
        protected = (self.reviewed_timing.protected_cue_positions(document)
                     if self.reviewed_timing is not None else set())

        pairs = [
            i for i, (left, right) in enumerate(zip(subtitles, subtitles[1:]))
            if right.index == left.index + 1
            and i not in protected and i + 1 not in protected
            and right.time_range.start_seconds - left.time_range.end_seconds >= 1.75
        ]
        if not pairs:
            return StageResult(self.name, context, {"decisions": decisions})
        try:
            result = subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-i", str(document.source_path),
                 "-ar", "16000", "-ac", "1", "-f", "s16le", "-"],
                capture_output=True, check=True,
            )
            samples = np.frombuffer(result.stdout, dtype="<i2")
            if not len(samples):
                raise ValueError("Audio decoder produced no samples")
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            logging.getLogger(__name__).warning("Automatic subtitle tail skipped: %s", error)
            return StageResult(self.name, context, {"decisions": decisions, "reason": "audio_decode_failed"})

        for i in pairs:
            left, right = subtitles[i:i + 2]
            end, following_start = left.time_range.end_seconds, right.time_range.start_seconds
            start_sample, stop_sample = (round(t * 16000) for t in (end, following_start))
            if not 0 <= start_sample < stop_sample <= len(samples):
                continue
            gap = samples[start_sample:stop_sample]
            count = len(gap) // 160
            frames = gap[:count * 160].reshape(count, 160).astype("float64")
            quiet = np.mean(frames * frames, axis=1) < (32768 * 10 ** (-55 / 20)) ** 2
            edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
            if not len(edges):
                continue
            onset, stop = max(zip(edges[::2], edges[1::2]), key=lambda run: run[1] - run[0])
            delay_ms = int(onset) * 10 + 120
            if onset == 0 or stop - onset < 175 or delay_ms > 450:
                continue
            revised_end = round(end + delay_ms / 1000, 6)
            if not end < revised_end < following_start:
                continue
            if any(j != i and end < cue.time_range.end_seconds
                   and revised_end > cue.time_range.start_seconds
                   for j, cue in enumerate(subtitles)):
                continue
            subtitles[i] = replace(left, time_range=TimeRange(left.time_range.start_seconds, revised_end))
            decisions.append({
                "subtitle_index": left.index, "original_end_seconds": end,
                "extended_end_seconds": revised_end,
                "quiet_range_ms_from_original_end": [int(onset) * 10, int(stop) * 10],
            })
        return StageResult(
            self.name, replace(context, document=replace(document, subtitles=tuple(subtitles))),
            {"decisions": decisions},
        )
