"""Inspect actual candidate spans in eight saved development inputs; no audio."""
import hashlib
import json
from collections import Counter
from pathlib import Path

from jp_learning_platform.infrastructure import word_subtitle_builder as b
from jp_learning_platform.infrastructure.japanese_display_syntax import GinzaDisplaySyntaxAnalyzer
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload

OUT = Path(__file__).resolve().parent
morph = SudachiMorphologicalAnalyzer()
syntax = GinzaDisplaySyntaxAnalyzer()
saved = json.loads((OUT / 'development-comparison.json').read_text())
rows = []
sentence_rows = []

def timing(text, bounds, start, end):
    left = [x for x in bounds if x[0] <= start]
    right = [x for x in bounds if x[0] >= end]
    if not left or not right:
        return dict(status='unmapped', duration=None)
    a, z = left[-1], right[0]
    return dict(status='exact_planning_boundaries' if a[0] == start and z[0] == end else 'enclosing_planning_units',
                start_char=a[0], end_char=z[0], start=a[1], end=z[1], duration=z[1]-a[1],
                enclosing_chars=z[0]-a[0], description='Saved planning endpoints, not audible speech duration; enclosing units may include characters outside the protected span.')

for item in saved['recordings']:
    path = Path(item['input'])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == item['input_sha256']
    d = json.loads(path.read_text())
    count = 0
    for seg in d['context']['document']['segments']:
        for index, raw in enumerate(seg['sentences']):
            s = _sentence_from_payload(raw)
            mm = morph.analyze(s.text)
            tt = syntax.analyze_dependencies(s.text)
            protected = b._necessary_nominal_connection_spans(s.text, mm, tt)
            if not protected:
                continue
            count += 1
            positions = []
            cursor = 0
            for m in mm:
                if not m.surface or m.surface.isspace():
                    continue
                start = s.text.find(m.surface, cursor)
                assert start >= 0
                end = start + len(m.surface)
                positions.append((start,end,m)); cursor=end
            tokens = {(t.start,t.end):t for t in tt}
            routes = []
            bounds = b._timed_boundaries(s)
            local = []
            for lo,hi in protected:
                witnesses = []
                for left,marker,right in zip(positions,positions[1:],positions[2:]):
                    ns,ne,n = left; cs,ce,c = marker; ps,pe,p = right
                    if pe != hi or ns < lo:
                        continue
                    noun,case,predicate = tokens.get((ns,ne)),tokens.get((cs,ce)),tokens.get((ps,pe))
                    if not (noun and case and predicate and noun.part_of_speech=='NOUN' and case.relation=='case' and case.head_start==ns and predicate.part_of_speech=='VERB'):
                        continue
                    if n.part_of_speech[:1] != ('名詞',) or c.part_of_speech[:2] not in {('助詞','格助詞'),('助詞','係助詞')} or p.part_of_speech[:2] != ('動詞','非自立可能') or not p.part_of_speech[5].startswith('連用形'):
                        continue
                    forward = noun.head_start==ps and noun.relation in {'nsubj','csubj','obl'}
                    reverse = predicate.head_start==ns and predicate.relation=='dep'
                    if forward or reverse:
                        witnesses.append(dict(noun_range=[ns,ne], predicate_range=[ps,pe], forward=forward, reverse_dep=reverse, noun_relation=noun.relation, predicate_relation=predicate.relation, predicate_form=p.part_of_speech[5]))
                assert witnesses, (item['recording'], s.text, lo,hi)
                f = any(w['forward'] for w in witnesses); r=any(w['reverse_dep'] for w in witnesses)
                route='both' if f and r else 'forward' if f else 'reverse_dep'
                routes.append(route)
                row=dict(recording=item['recording'],segment=seg['position'],sentence_index=index,
                         sentence_text=s.text,start_char=lo,end_char=hi,text=s.text[lo:hi],chars=hi-lo,
                         over_42_chars=hi-lo>42,route=route,witnesses=witnesses,
                         planning_time=timing(s.text,bounds,lo,hi))
                row['over_10_seconds_on_saved_planning_time'] = None if row['planning_time']['duration'] is None else row['planning_time']['duration']>10
                local.append(row);rows.append(row)
            # Overlapping envelopes can jointly block a longer interval; merely
            # touching envelopes leave their shared endpoint available.
            merged=[]
            for lo,hi in protected:
                if merged and lo < merged[-1][1]:merged[-1][1]=max(hi,merged[-1][1])
                else:merged.append([lo,hi])
            sentence_rows.append(dict(recording=item['recording'],segment=seg['position'],sentence_index=index,
                                      span_count=len(local),routes=sorted(set(routes)),
                                      overlapping_union=[dict(range=[lo,hi],chars=hi-lo,planning_time=timing(s.text,bounds,lo,hi)) for lo,hi in merged]))
    assert count == item['recognized_structure']
    print(item['recording'],count,flush=True)
summary=dict(scope='Actual protected character spans; planning time is not audio truth. No model transcription/alignment or listening.',
             builder_sha256=hashlib.sha256(Path(b.__file__).read_bytes()).hexdigest(),
             recognized_sentences=len(sentence_rows),protected_spans=len(rows),span_routes=dict(Counter(x['route'] for x in rows)),
             sentence_route_sets=dict(Counter('+'.join(x['routes']) for x in sentence_rows)),
             over_42_chars=sum(x['over_42_chars'] for x in rows),
             over_10_seconds_on_saved_planning_time=sum(x['over_10_seconds_on_saved_planning_time'] is True for x in rows),
             time_mapping=dict(Counter(x['planning_time']['status'] for x in rows)),
             max_chars=max(x['chars'] for x in rows),max_planning_duration=max(x['planning_time']['duration'] for x in rows if x['planning_time']['duration'] is not None),
             overlapping_union_over_42=sum(u['chars']>42 for x in sentence_rows for u in x['overlapping_union']),
             overlapping_union_over_10_seconds=sum(u['planning_time']['duration'] is not None and u['planning_time']['duration']>10 for x in sentence_rows for u in x['overlapping_union']))
(OUT/'protected-span-audit.json').write_text(json.dumps(dict(summary=summary,spans=rows,sentences=sentence_rows),ensure_ascii=False,indent=2)+'\n')
print(json.dumps(summary,ensure_ascii=False,indent=2))
