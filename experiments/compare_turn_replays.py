"""Compare two saved final outputs; reference labels are candidates, never ground-truth scores."""
import argparse
import csv
import json
import re
import unicodedata
from pathlib import Path
from jp_learning_platform.cross_speaker_merge_audit import audit, same_turn_split_candidates, units_from_artifact, reference_lines, DEFAULT_SPEAKER_PATTERN


def compact(s):
    return ''.join(c for c in unicodedata.normalize('NFKC', s) if not c.isspace() and not unicodedata.category(c).startswith('P'))


def boundaries(items):
    text = ''; points = {}
    for item in items:
        text += compact(item['text'])
        points[len(text)] = (item.get('start_seconds'), item.get('end_seconds'))
    points.pop(len(text), None)
    return text, points


def reference_relation(text, offset, reference):
    left, right = text[max(0, offset-12):offset], text[offset:offset+12]
    if len(left) < 4 or len(right) < 4:
        return 'unknown', ''
    lines = reference_lines(reference, re.compile(DEFAULT_SPEAKER_PATTERN))
    same = [(line[3], line[4]) for line in lines if line[3] and left + right in line[0]]
    different = [(a[3], b[3], a[4], b[4]) for a, b in zip(lines, lines[1:])
                 if a[3] and b[3] and a[3] != b[3] and a[0].endswith(left) and b[0].startswith(right)]
    if len(same) == 1 and not different:
        return 'same_speaker_candidate', str(same[0][1])
    if len(different) == 1 and not same:
        return 'different_speakers_candidate', f'{different[0][2]}|{different[0][3]}'
    return 'unknown', ''


def main():
    p = argparse.ArgumentParser(); p.add_argument('before', type=Path); p.add_argument('after', type=Path); p.add_argument('reference', type=Path); p.add_argument('--output', type=Path, required=True); a = p.parse_args()
    a.output.mkdir(parents=True, exist_ok=False)
    old=json.loads(a.before.read_text()); new=json.loads(a.after.read_text()); ref=a.reference.read_text()
    summary={'baseline':str(a.before),'current':str(a.after),'reference':str(a.reference),'note':'Candidates only: exact-reference matching misses short responses, missing/ambiguous reference and paraphrases. Same-speaker cut is not automatically wrong; no audio verified.'}
    changes=[]
    for kind in ('sentence','cue'):
        def units(doc):
            return doc['subtitles'] if kind=='cue' else [s for seg in doc['segments'] for s in seg['sentences']]
        left, right=units(old),units(new); tx,x=boundaries(left);ty,y=boundaries(right)
        details={'same_normalized_text':tx==ty,'before_units':len(left),'after_units':len(right)}
        if tx==ty:
            for typ, indexes, source in [('added',set(y)-set(x),y),('removed',set(x)-set(y),x)]:
                details[typ]=len(indexes)
                for pos in sorted(indexes):
                    label,lines=reference_relation(tx,pos,ref)
                    changes.append({'kind':kind,'change':typ,'character_offset':pos,'left_end_seconds':source[pos][1],
                                    'left_context':tx[max(0,pos-50):pos],'right_context':tx[pos:pos+50],
                                    'reference_relation':label,'reference_lines':lines,'human_label':'','review_note':''})
        summary[kind]=details
    for mode,doc in [('before',old),('after',new)]:
        _, units=units_from_artifact(doc)
        merges,m=audit(units,ref); splits,sc=same_turn_split_candidates(units,ref)
        summary[mode+'_reference']={'merge_counts':m['counts'],'unmatched':len(m['unaligned']),'ambiguous_reference_labels':len(m['ambiguous_reference_labels']),'split_counts':sc}
        (a.output/(mode+'-unaligned.json')).write_text(json.dumps(m['unaligned'],ensure_ascii=False,indent=2)+'\n')
        for filename,rows in [('merges',merges),('same-turn-splits',splits)]:
            path=a.output/(mode+'-'+filename+'.json');path.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n')
    fields=['kind','change','character_offset','left_end_seconds','left_context','right_context','reference_relation','reference_lines','human_label','review_note']
    with (a.output/'changed-boundaries.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(changes)
    (a.output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(summary,ensure_ascii=False))
if __name__=='__main__':main()
