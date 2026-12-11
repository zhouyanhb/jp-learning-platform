"""Apply reviewed earlier starts or revised endings to exact audio/cue identities."""
from dataclasses import dataclass, replace
import hashlib
import json
import logging
import math
import re

from jp_learning_platform.domain import TimeRange
from jp_learning_platform.workflow.runtime import StageResult


@dataclass(frozen=True)
class ReviewedSubtitleTimingStage:
    catalog_json: str
    name: str = 'reviewed-subtitle-timing'

    def __post_init__(self):
        try:
            catalog = json.loads(self.catalog_json)
            if (not isinstance(catalog, dict) or type(catalog.get('version')) is not int
                    or catalog['version'] != 1 or not isinstance(catalog.get('recordings'), list)):
                raise ValueError('expected version 1 and a recordings list')
            seen = set()
            for entry in catalog['recordings']:
                if not isinstance(entry, dict) or not isinstance(entry.get('filename'), str) or not entry['filename'].strip():
                    raise ValueError('each recording needs a nonempty filename')
                if not isinstance(entry.get('sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', entry['sha256']):
                    raise ValueError('each recording needs a lowercase SHA-256')
                if not isinstance(entry.get('corrections'), list):
                    raise ValueError('each recording needs a corrections list')
                for item in entry['corrections']:
                    if not isinstance(item, dict) or not isinstance(item.get('text'), str) or not item['text'].strip():
                        raise ValueError('each correction needs nonempty subtitle text')
                    start, end, _, _ = self.reviewed_times(item)
                    key = (entry['sha256'], item['text'], start, end)
                    if key in seen:
                        raise ValueError('duplicate reviewed subtitle identity')
                    seen.add(key)
        except (TypeError, ValueError) as error:
            raise ValueError(f'Invalid reviewed subtitle timing catalog: {error}') from error

    @staticmethod
    def reviewed_times(item):
        """Validate optional reviewed edges; an omitted edge remains unchanged."""
        changed = [key for key in ('reviewed_start_seconds', 'reviewed_end_seconds') if key in item]
        if not changed:
            raise ValueError('a correction needs a reviewed start or end')
        values = [item.get(key) for key in ('original_start_seconds', 'original_end_seconds', *changed)]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            raise ValueError('correction times must be finite numbers')
        start, end = float(item['original_start_seconds']), float(item['original_end_seconds'])
        revised_start = float(item.get('reviewed_start_seconds', start))
        revised_end = float(item.get('reviewed_end_seconds', end))
        if not 0 <= start < end:
            raise ValueError('original cue must have a positive time range')
        if 'reviewed_start_seconds' in item and not 0 <= revised_start < start:
            raise ValueError('reviewed start must be nonnegative and earlier than the original start')
        if 'reviewed_end_seconds' in item and (revised_end <= start or revised_end == end):
            raise ValueError('reviewed ending must change the end of a positive cue')
        return start, end, revised_start, revised_end

    @staticmethod
    def _sha256(path):
        digest = hashlib.sha256()
        with path.open('rb') as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(chunk)
        return digest.hexdigest()

    def protected_cue_positions(self, document):
        subtitles = document.subtitles
        protected = set()
        catalog = json.loads(self.catalog_json)
        digest = self._sha256(document.source_path)
        for entry in catalog["recordings"]:
            if entry["sha256"] != digest:
                continue
            for item in entry["corrections"]:
                start, end, _, _ = self.reviewed_times(item)
                protected.update(
                    i for i, cue in enumerate(subtitles)
                    if cue.text == item["text"]
                    and abs(cue.time_range.start_seconds - start) < .001
                    and abs(cue.time_range.end_seconds - end) < .001
                )
        return protected

    def run(self, context):
        catalog = json.loads(self.catalog_json)
        entries = catalog['recordings']
        decisions = []
        subtitles = list(context.document.subtitles)
        digest = None
        if not entries:
            decisions.append({'status': 'not_applied', 'reason': 'catalog_empty'})
        if entries:
            digest = self._sha256(context.document.source_path)
            for entry in entries:
                if entry['sha256'] != digest:
                    if entry['filename'] != context.document.source_path.name:
                        continue
                    decisions.append({'status': 'not_applied', 'reason': 'audio_sha256_mismatch', 'filename': entry['filename']})
                    continue
                if not entry['corrections']:
                    decisions.append({'status': 'not_applied', 'reason': 'no_corrections_for_audio', 'filename': entry['filename']})
                for item in entry['corrections']:
                    start, end, _, _ = self.reviewed_times(item)
                    matches = [i for i, cue in enumerate(subtitles)
                        if cue.text == item['text']
                        and abs(cue.time_range.start_seconds - start) < 0.001
                        and abs(cue.time_range.end_seconds - end) < 0.001]
                    decision = {'text': item['text'], 'original_start_seconds': start,
                        'original_end_seconds': end}
                    decision.update({key: float(item[key]) for key in
                                     ('reviewed_start_seconds', 'reviewed_end_seconds') if key in item})
                    if len(matches) != 1:
                        decision.update(status='not_applied', reason='cue_missing_or_ambiguous', matches=len(matches))
                    else:
                        i = matches[0]
                        actual = subtitles[i].time_range
                        revised_start = float(item.get('reviewed_start_seconds', actual.start_seconds))
                        revised_end = float(item.get('reviewed_end_seconds', actual.end_seconds))
                        end_is_reviewed = 'reviewed_end_seconds' in item
                        extends_end = end_is_reviewed and revised_end > end
                        if ('reviewed_start_seconds' in item and revised_start >= actual.start_seconds
                                or end_is_reviewed and (
                                    revised_end <= actual.start_seconds
                                    or revised_end == actual.end_seconds
                                    or extends_end != (revised_end > actual.end_seconds)
                                )):
                            raise ValueError('Reviewed edges must remain valid on the matched cue.')
                        if extends_end and i == len(subtitles) - 1:
                            decision.update(status='not_applied', reason='reviewed_extension_has_no_following_cue')
                        elif any(j != i and revised_start < other.time_range.end_seconds
                               and revised_end > other.time_range.start_seconds
                               for j, other in enumerate(subtitles)):
                            decision.update(status='not_applied', reason='reviewed_range_overlaps_other_cue')
                        else:
                            subtitles[i] = replace(subtitles[i], time_range=TimeRange(revised_start, revised_end))
                            decision.update(status='applied', subtitle_index=subtitles[i].index)
                    decisions.append(decision)
            if not any(entry['sha256'] == digest for entry in entries):
                if not decisions:
                    decisions.append({'status': 'not_applied', 'reason': 'audio_not_in_catalog',
                                      'filename': context.document.source_path.name})
        for decision in decisions:
            if decision['status'] == 'not_applied':
                logging.getLogger(__name__).warning('Reviewed subtitle timing not applied: %s (%s)',
                                                    decision['reason'], decision.get('text', decision.get('filename', '')))
        return StageResult(self.name, replace(context, document=replace(context.document, subtitles=tuple(subtitles))),
                           {'decisions': decisions, 'audio_sha256': digest})
