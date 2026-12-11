"""Use a stable audio pause to repair abnormally held final aligned words."""
from dataclasses import dataclass, replace
from hashlib import sha256
import inspect
from statistics import median
from jp_learning_platform.domain import TimeRange
from jp_learning_platform.infrastructure.short_response_timing import detect_short_response_end
from jp_learning_platform.workflow.alignment_tail_stage import AlignmentTailRepair


MIN_SHORTENING_SECONDS = .4
EARLIEST_END_OFFSET_SECONDS = .08
MAX_DETECTION_WINDOW_SECONDS = 30


def lexical_indexes(texts):
    """Positions of words that carry sound; punctuation and symbols do not."""
    return [i for i, text in enumerate(texts) if any(c.isalnum() for c in text)]


def baseline_per_character(spans):
    """Median seconds per character of the other spoken words; ``spans`` are (duration, length)."""
    values = [duration / max(1, length) for duration, length in spans if duration > 0]
    return median(values) if values else .2


def is_outlier_word(duration, length, baseline, minimum_duration, outlier_ratio):
    return not (duration < minimum_duration or duration / max(1, length) < outlier_ratio * baseline)


def accepts_detected_end(start, end, detected, minimum_shortening=MIN_SHORTENING_SECONDS):
    return not (detected is None or detected <= start or end - detected < minimum_shortening)


@dataclass(frozen=True)
class AudioAlignmentTailRepairer:
    minimum_duration_seconds: float = 2.
    outlier_ratio: float = 8.
    end_detector: object = detect_short_response_end

    def cache_fingerprint_identity(self) -> str:
        """Digest of the decision helpers and detector code the stage fingerprint cannot see.

        The pipeline fingerprints a stage by its class source and field values. The rules live
        in module-level helpers and in the detector function, so a change there must be
        declared here or a cached result from the old rule would be reused.
        """
        from jp_learning_platform.infrastructure import short_response_timing
        sources = []
        for function in (lexical_indexes, baseline_per_character, is_outlier_word, accepts_detected_end):
            sources.append(inspect.getsource(function))
        detector = self.end_detector
        functions = [detector]
        if detector is detect_short_response_end:
            functions = [short_response_timing.detect_short_response_end,
                         short_response_timing.decode_audio_window, short_response_timing.quiet_tail_end]
        for function in functions:
            try:
                sources.append(inspect.getsource(function))
            except (OSError, TypeError):
                sources.append(getattr(function, '__qualname__', repr(type(function))))
        sources.append(repr((MIN_SHORTENING_SECONDS, EARLIEST_END_OFFSET_SECONDS, MAX_DETECTION_WINDOW_SECONDS)))
        return 'alignment-tail-v1:' + sha256('\n'.join(sources).encode('utf-8')).hexdigest()

    def repair(self, source_path, segments):
        output = []; decisions = []
        for segment in segments:
            sentences = []
            for sentence in segment.sentences:
                words = list(sentence.words)
                lexical = lexical_indexes([w.text for w in words])
                if not lexical:
                    sentences.append(sentence); continue
                index = lexical[-1]; word = words[index]
                baseline = baseline_per_character(
                    [(words[i].time_range.duration_seconds, len(words[i].text)) for i in lexical[:-1]])
                duration = word.time_range.duration_seconds
                if not is_outlier_word(duration, len(word.text), baseline,
                                       self.minimum_duration_seconds, self.outlier_ratio):
                    sentences.append(sentence); continue
                end = self.end_detector(source_path, word.time_range.start_seconds,
                    min(word.time_range.end_seconds, word.time_range.start_seconds + MAX_DETECTION_WINDOW_SECONDS),
                    earliest_end=word.time_range.start_seconds + EARLIEST_END_OFFSET_SECONDS)
                if not accepts_detected_end(word.time_range.start_seconds, word.time_range.end_seconds, end):
                    sentences.append(sentence); continue
                words[index] = replace(word,time_range=TimeRange(word.time_range.start_seconds,end))
                # Trailing punctuation is non-spoken and must stay inside the repaired span.
                for trailing in range(index+1,len(words)):
                    words[trailing] = replace(words[trailing],time_range=TimeRange(end,end))
                sentences.append(replace(sentence,words=tuple(words),learning_words=(),
                    time_range=TimeRange(sentence.time_range.start_seconds,end)))
                decisions.append(dict(segment_position=segment.position,text=sentence.text,
                    word_index=index,word=word.text,original_start_seconds=word.time_range.start_seconds,
                    original_end_seconds=word.time_range.end_seconds,repaired_end_seconds=end,
                    evidence='abnormal_final_word_duration_and_recorded_stable_quiet_interval'))
            output.append(replace(segment,sentences=tuple(sentences)))
        return AlignmentTailRepair(tuple(output),tuple(decisions))
