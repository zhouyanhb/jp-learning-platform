"""Opt-in playback tail extension using two MFA windows."""
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from jp_learning_platform.domain import TimeRange
from jp_learning_platform.workflow.runtime import StageResult
from jp_learning_platform.workflow.reviewed_subtitle_timing_stage import ReviewedSubtitleTimingStage
from jp_learning_platform.workflow.automatic_subtitle_onset_stage import (
    _MfaSession, check_automatic_subtitle_onset_dependencies,
)

WINDOW_MARGINS = (.35, .70)
AGREEMENT_SECONDS = .02
QUIET_RMS = 10 ** (-55 / 20)


def aligned_edges(payload, left_tokens, right_tokens, origin):
    """Require exact complete word labels and a finite spoken phone at each edge."""
    tiers = payload.get('tiers', {})
    words = [entry for entry in tiers.get('words', {}).get('entries', []) if entry[2]]
    if not left_tokens or not right_tokens or [w[2] for w in words] != left_tokens + right_tokens:
        return None
    if any(not math.isfinite(t) or t < 0 for w in words for t in w[:2]):
        return None
    if any(w[0] >= w[1] for w in words) or any(a[1] > b[0] + 1e-5 for a, b in zip(words, words[1:])):
        return None
    phones = tiers.get('phones', {}).get('entries', [])
    def edge(word, last):
        inside = [p for p in phones if p[2] and p[0] >= word[0] - 1e-5 and p[1] <= word[1] + 1e-5]
        if not inside or any(not math.isfinite(t) or t < 0 for p in inside for t in p[:2]):
            return None
        if any(p[0] >= p[1] for p in inside) or any(a[1] > b[0] + 1e-5 for a, b in zip(inside, inside[1:])):
            return None
        target = inside[-1] if last else inside[0]
        if target[2].partition('_')[0] in {'sil', 'spn', '<unk>'}:
            return None
        return origin + target[1 if last else 0]
    final_end = edge(words[len(left_tokens) - 1], True)
    following_start = edge(words[len(left_tokens)], False)
    if final_end is None or following_start is None or final_end >= following_start:
        return None
    return dict(left_end=final_end, right_start=following_start)



def extension_end(observations, original_end, final_word_start, following):
    if len(observations) != 2 or any(edge is None for edge in observations):
        return None
    first, second = observations
    if any(abs(first[key] - second[key]) > AGREEMENT_SECONDS + 1e-8
           for key in ("left_end", "right_start")):
        return None
    end = round(max(first["left_end"], second["left_end"]), 6)
    next_onset = min(first["right_start"], second["right_start"])
    if (end - original_end > AGREEMENT_SECONDS + 1e-8
            and final_word_start < end < next_onset <= following.end_seconds
            and end < following.start_seconds):
        return end
    return None


def shared_boundary(observations, left, right):
    """Choose an earlier common edge only when both windows support it."""
    if len(observations) != 2 or any(edge is None for edge in observations):
        return None
    if abs(left.end_seconds - right.start_seconds) > 1e-6:
        return None
    first, second = observations
    if any(abs(first[key] - second[key]) > .020001
           for key in ("left_end", "right_start")):
        return None
    lo = max(edge["left_end"] for edge in observations)
    hi = min(edge["right_start"] for edge in observations)
    if (left.end_seconds - max(edge["right_start"] for edge in observations) < .10 - 1e-8
            or not left.start_seconds < lo < hi < right.end_seconds):
        return None
    candidate = round((lo + hi) / 2, 3)
    return candidate if lo < candidate < hi else None


@dataclass(frozen=True)
class PhoneticSubtitleTailStage:
    reviewed_timing: ReviewedSubtitleTimingStage | None = None
    name: str = "phonetic-subtitle-tail"
    repair_shared_boundary: bool = False

    def run(self, context):
        import numpy as np
        from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
        from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window

        document = context.document
        cues = document.subtitles
        sentences = [sentence for segment in document.segments for sentence in segment.sentences]
        protected = self.reviewed_timing.protected_cue_positions(document) if self.reviewed_timing else set()
        analyzer = SudachiMorphologicalAnalyzer()
        pairs = {}
        for i, (left, right) in enumerate(zip(cues, cues[1:])):
            gap = right.time_range.start_seconds - left.time_range.end_seconds
            eligible_gap = (abs(gap) <= 1e-6 if self.repair_shared_boundary else .1 <= gap < 1.75)
            if (i in protected or i + 1 in protected or right.index != left.index + 1
                    or not eligible_gap
                    or left.source_sentence_index is None
                    or left.source_sentence_index >= len(sentences)):
                continue
            if self.repair_shared_boundary and (
                right.source_sentence_index is None or left.source_sentence_index == right.source_sentence_index
            ):
                continue
            sentence = sentences[left.source_sentence_index]
            if left.end_char != len(sentence.text):
                continue
            last = next((word for word in reversed(sentence.words)
                         if any(char.isalnum() for char in word.text)), None)
            if last is None:
                continue
            tokens = [[m.surface for m in analyzer.analyze(cue.text)
                       if m.surface.strip() and m.part_of_speech[0] not in {"補助記号", "空白"}]
                      for cue in (left, right)]
            if all(tokens):
                pairs[i] = (last.time_range.start_seconds, tokens)

        decisions = []
        if not pairs:
            return StageResult(self.name, context, {"pairs": 0, "decisions": decisions})

        executable = check_automatic_subtitle_onset_dependencies()
        missing = set()
        observations = {i: [] for i in pairs}
        with TemporaryDirectory(prefix="jp-phonetic-tail-") as temporary:
            root = Path(temporary)
            with _MfaSession(executable, root) as session:
                for number, margin in enumerate(WINDOW_MARGINS):
                    window = root / str(number)
                    corpus = window / "corpus"
                    corpus.mkdir(parents=True)
                    aligned = window / "aligned"
                    origins = {}
                    for i, (_, tokens) in pairs.items():
                        start = max(0., cues[i].time_range.start_seconds - margin)
                        end = cues[i + 1].time_range.end_seconds + margin
                        origins[i] = start
                        subprocess.run(
                            ["ffmpeg", "-nostdin", "-v", "error", "-n", "-ss", str(start),
                             "-i", str(document.source_path), "-t", str(end - start),
                             "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(corpus / f"{i}.wav")],
                            check=True, capture_output=True,
                        )
                        (corpus / f"{i}.lab").write_text(
                            " ".join(tokens[0] + tokens[1]) + "\n", encoding="utf-8"
                        )
                    session.align([dict(corpus=str(corpus), output=str(aligned),
                                        temporary=str(window / "mfa"))], f"tail-window-{number}")
                    for i, (_, tokens) in pairs.items():
                        path = aligned / f"{i}.json"
                        if not path.is_file():
                            missing.add(i)
                        edge = aligned_edges(json.loads(path.read_text(encoding="utf-8")),
                                             *tokens, origins[i]) if path.is_file() else None
                        observations[i].append(edge)

        updated = list(cues)
        for i, (last_start, _) in pairs.items():
            left, right = updated[i:i + 2]
            if self.repair_shared_boundary:
                boundary = shared_boundary(observations[i], left.time_range, right.time_range)
                if boundary is None or any(
                    j not in {i, i + 1} and boundary < cue.time_range.end_seconds
                    and right.time_range.start_seconds > cue.time_range.start_seconds
                    for j, cue in enumerate(updated)
                ):
                    continue
                samples = decode_audio_window(document.source_path, boundary - .02, boundary + .02)
                if samples is None or len(samples) < 600:
                    continue
                if not float(np.sqrt(np.mean(samples ** 2))) < QUIET_RMS:
                    continue
                updated[i] = replace(left, time_range=TimeRange(left.time_range.start_seconds, boundary))
                updated[i + 1] = replace(right, time_range=TimeRange(boundary, right.time_range.end_seconds))
                decisions.append(dict(left_index=left.index, right_index=right.index,
                                      original_boundary_seconds=left.time_range.end_seconds,
                                      revised_boundary_seconds=boundary, observations=observations[i]))
                continue
            old_end = left.time_range.end_seconds
            end = extension_end(observations[i], old_end, last_start, right.time_range)
            if end is None or any(j != i and old_end < cue.time_range.end_seconds
                                  and end > cue.time_range.start_seconds
                                  for j, cue in enumerate(updated)):
                continue
            samples = decode_audio_window(document.source_path, end, end + .01)
            if samples is None or len(samples) < 160:
                continue
            rms = float(np.sqrt(np.mean(samples[:160].astype("float64") ** 2)))
            if not rms < QUIET_RMS:
                continue
            updated[i] = replace(left, time_range=TimeRange(left.time_range.start_seconds, end))
            decisions.append(dict(subtitle_index=left.index, original_end_seconds=old_end,
                                  extended_end_seconds=end, observations=observations[i]))
        return StageResult(self.name, replace(context, document=replace(document, subtitles=tuple(updated))),
                           {"pairs": len(pairs), "decisions": decisions,
                            **({"missing_windows": sorted(missing)} if missing else {})})


@dataclass(frozen=True)
class PhoneticSharedBoundaryStage(PhoneticSubtitleTailStage):
    name: str = "phonetic-shared-boundary"
    repair_shared_boundary: bool = True
