"""Use a stable audio pause to repair abnormally held final aligned words."""
from dataclasses import dataclass, replace
from statistics import median
from jp_learning_platform.domain import TimeRange
from jp_learning_platform.infrastructure.short_response_timing import detect_short_response_end
from jp_learning_platform.workflow.alignment_tail_stage import AlignmentTailRepair


@dataclass(frozen=True)
class AudioAlignmentTailRepairer:
    minimum_duration_seconds: float = 2.
    outlier_ratio: float = 8.
    end_detector: object = detect_short_response_end

    def repair(self, source_path, segments):
        output = []; decisions = []
        for segment in segments:
            sentences = []
            for sentence in segment.sentences:
                words = list(sentence.words)
                lexical = [i for i,w in enumerate(words) if any(c.isalnum() for c in w.text)]
                if not lexical:
                    sentences.append(sentence); continue
                index = lexical[-1]; word = words[index]
                baselines = [words[i].time_range.duration_seconds / max(1,len(words[i].text))
                             for i in lexical[:-1] if words[i].time_range.duration_seconds > 0]
                baseline = median(baselines) if baselines else .2
                duration = word.time_range.duration_seconds
                if (duration < self.minimum_duration_seconds
                        or duration / max(1,len(word.text)) < self.outlier_ratio * baseline):
                    sentences.append(sentence); continue
                end = self.end_detector(source_path, word.time_range.start_seconds,
                    min(word.time_range.end_seconds, word.time_range.start_seconds + 30),
                    earliest_end=word.time_range.start_seconds + .08)
                if (end is None or end <= word.time_range.start_seconds
                        or word.time_range.end_seconds - end < .4):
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
