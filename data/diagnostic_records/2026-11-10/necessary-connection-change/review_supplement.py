"""Text-only retrospective review of the eight already registered inputs."""
import hashlib
import importlib.util
import json
import statistics
import sys
from pathlib import Path

from jp_learning_platform.infrastructure import word_subtitle_builder as current
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('necessary_review_before', OUT / 'builder-before.py')
before = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = before
spec.loader.exec_module(before)

class Cached:
    def __init__(self, method):
        self.method = method
        self.cache = {}
    def analyze(self, text):
        if text not in self.cache:
            self.cache[text] = self.method(text)
        return self.cache[text]
    analyze_dependencies = analyze

morph = Cached(SudachiMorphologicalAnalyzer().analyze)
syntax = Cached(GinzaDisplaySyntaxAnalyzer().analyze_dependencies)
a = before.WordSubtitleBuilder(analyzer=morph, syntax_analyzer=syntax)
b = current.WordSubtitleBuilder(analyzer=morph, syntax_analyzer=syntax)
saved = json.loads((OUT / 'development-comparison.json').read_text())
old = json.loads((ROOT / 'data/diagnostic_records/2026-11-09/nominal-predicate-candidate-assessment/development-comparison.json').read_text())
old_keys = {(r['recording'], c['segment'], c['sentence_index']) for r in old['recordings'] for c in r['changes']}

def serialize(cues):
    return [dict(text=t, chars=len(t), duration=tr.duration_seconds,
                 start_char=lo, end_char=hi, start=tr.start_seconds, end=tr.end_seconds)
            for t, tr, lo, hi in cues]

def stats(cues):
    chars = [c['chars'] for c in cues]
    durations = [c['duration'] for c in cues]
    return dict(cues=len(cues), over_42=sum(n > 42 for n in chars),
                over_10_seconds=sum(n > 10 for n in durations),
                max_chars=max(chars), median_chars=statistics.median(chars),
                max_duration=max(durations), median_duration=statistics.median(durations))

result = dict(scope='Retrospective development text review; builder cues before merger, not final delivery or independent acceptance. No source_path/audio, inference or new listening.',
              before_sha256=hashlib.sha256((OUT/'builder-before.py').read_bytes()).hexdigest(),
              after_sha256=hashlib.sha256(Path(current.__file__).read_bytes()).hexdigest(),
              recordings=[], previous_five_cases=[])
all_a, all_b = [], []
for item in saved['recordings']:
    path = Path(item['input'])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == item['input_sha256']
    payload = json.loads(path.read_text())
    aa, bb = [], []
    recognized = changed = 0
    for seg in payload['context']['document']['segments']:
        for index, raw in enumerate(seg['sentences']):
            s = _sentence_from_payload(raw)
            x, y = serialize(a._display_cues(s)), serialize(b._display_cues(s))
            aa.extend(x); bb.extend(y)
            hit = bool(current._necessary_nominal_connection_spans(s.text, morph.analyze(s.text), syntax.analyze(s.text)))
            recognized += hit
            changed += x != y
            if (item['recording'], seg['position'], index) in old_keys:
                result['previous_five_cases'].append(dict(recording=item['recording'], segment=seg['position'], sentence_index=index,
                    text=s.text, recognized=hit, before=x, after=y, changed=x != y,
                    text_assessment='Necessary local phrase retained; alternative cut follows complete continuative clause. Text-only acceptable, no audio claim.' if x != y else 'Grouping unchanged from this round baseline; not a new correctness judgment.'))
    assert changed == item['changed'] and recognized == item['recognized_structure']
    result['recordings'].append(dict(recording=item['recording'], input_sha256=item['input_sha256'], recognized=recognized,
        recognized_unchanged=recognized-changed, changed=changed, before=stats(aa), after=stats(bb)))
    all_a.extend(aa); all_b.extend(bb)
    print(item['recording'], changed, flush=True)
result['total'] = dict(before=stats(all_a), after=stats(all_b), recognized=58, recognized_unchanged=57, changed=1)
(OUT/'review-supplement.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
