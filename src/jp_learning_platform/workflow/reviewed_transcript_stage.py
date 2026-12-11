"""Apply source-scoped, reviewed corrections before forced audio alignment."""
from dataclasses import dataclass, replace
import json
import unicodedata
from jp_learning_platform.domain import Segment, Sentence, TimeRange
from jp_learning_platform.workflow.runtime import StageResult


def compact(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text) if not c.isspace())


@dataclass(frozen=True)
class ReviewedTranscriptStage:
    catalog_json: str
    name: str = 'reviewed-transcript-corrections'

    def run(self, context):
        catalog = json.loads(self.catalog_json)
        entry = catalog.get(context.document.source_path.name)
        segments = list(context.document.segments)
        decisions = []
        for patch in entry['corrections'] if entry else ():
            text = ''.join(compact(s.text) for s in segments)
            old, new = compact(patch['before']), compact(patch['after'])
            count = text.count(old)
            if count != 1:
                decisions.append(dict(before=old, after=new,
                    status='not_applied', reason='missing_or_ambiguous_source', occurrences=count))
                continue
            start = text.index(old); end = start + len(old)
            offsets = []; cursor = 0
            for s in segments:
                offsets.append((cursor, cursor + len(compact(s.text))))
                cursor = offsets[-1][1]
            indexes = [i for i,(lo,hi) in enumerate(offsets) if lo < end and hi > start]
            first, last = indexes[0], indexes[-1]
            lo = offsets[first][0]
            # Matching ignores whitespace, but whitespace outside the patch
            # remains an input boundary hint for alignment and sentence repair.
            # Do not compact the entire ASR segment for a local word correction.
            original = ''.join(unicodedata.normalize('NFKC', s.text)
                               for s in segments[first:last+1])
            character_positions = [i for i, c in enumerate(original) if not c.isspace()]
            patch_start = character_positions[start - lo]
            patch_end = character_positions[end - lo - 1] + 1
            repaired = original[:patch_start] + new + original[patch_end:]
            time = TimeRange(segments[first].time_range.start_seconds, segments[last].time_range.end_seconds)
            # Stale ASR word times must not survive a textual correction.
            sentence = Sentence(repaired, time)
            segments[first:last+1] = [Segment(first, repaired, time, (sentence,))]
            decisions.append(dict(before=old, after=new, status='applied',
                reference=entry['reference'], start_seconds=time.start_seconds,
                end_seconds=time.end_seconds, requires_forced_alignment=True))
        segments = tuple(replace(s, position=i) for i,s in enumerate(segments))
        return StageResult(stage_name=self.name,
            context=replace(context, document=replace(context.document, segments=segments)),
            data={'decisions': decisions})
