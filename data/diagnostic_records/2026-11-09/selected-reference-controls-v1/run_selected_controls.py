"""Run the existing selected-decision inventory and reference-control helpers only."""
import csv
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from experiments.audit_accepted_homophones import inventory, compare_selected_reference
from jp_learning_platform.homophone_confirmation_layer import attach_confirmations

OUT = Path(__file__).resolve().parent
BASE = ROOT/'data/diagnostic_records/2026-11-09/near-sound-gap-inventory'
manifest_path = BASE/'manifest.json'
manifest = json.loads(manifest_path.read_text())
catalog_path = ROOT/'data/homophone_confirmation_evidence/catalog.json'
catalog = json.loads(catalog_path.read_text())
report = {'scope':'Only policy-selected decisions in six registered development recordings. '
                   'Text-only reference controls, not correction effectiveness, error counts or new listening. '
                   'No ASR/alignment/candidate-scoring rerun. Reference consistency is not human confirmation.',
          'reference_method':'NFKC/whitespace/punctuation normalizer shared with reference_diff. '
                             'Exact matching block must contain the full target and context on both sides '
                             'unless at a source-sentence edge; context must occur uniquely in reference. '
                             'Ambiguous, both-supported and unresolved mappings remain separate. '
                             'Single-target alternative does not claim to rebuild applied output.',
          'registered_input_manifest_sha256':hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
          'confirmation_catalog_sha256':hashlib.sha256(catalog_path.read_bytes()).hexdigest(),
          'recordings':[]}
allrows=[]
for item in manifest['inputs']:
    paths={k:Path(item[k]['path']) for k in ['input','homophone','reference']}
    for k,path in paths.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest()==item[k]['sha256'],(item['recording'],k)
    rows,meta=inventory(paths['input'],paths['homophone'])
    compared=compare_selected_reference(rows,paths['reference'].read_text(encoding='utf-8-sig'))
    source=json.loads(paths['input'].read_text())
    adapters=[{**r,'segment':r['segment'],'start_char':r['target_start'],
               'source_sentence':r['original_sentence'],'target_surface':r['original'],'candidate':r['selected']}
              for r in compared]
    annotated,layer=attach_confirmations(adapters,{},source,item['input']['sha256'],catalog,
                                        candidate_role='policy_selected')
    for r in annotated:
        for field in ['start_char','source_sentence','target_surface','candidate']:
            r.pop(field)
        r['recording']=item['recording']
        r['reference_path']=str(paths['reference'])
        allrows.append(r)
    sub=OUT/item['recording'];sub.mkdir(exist_ok=True)
    (sub/'rows.json').write_text(json.dumps(annotated,ensure_ascii=False,indent=2)+'\n')
    counts=Counter(r['reference_control']['status'] for r in annotated)
    per={'recording':item['recording'],'selected':len(annotated),'applied':meta['applied_count'],
         'reference_controls':dict(counts),'human_evidence':dict(Counter(r['confirmation']['status'] for r in annotated)),
         'input_metadata':meta,'reference_sha256':item['reference']['sha256'],
         'confirmation_layer':layer['confirmation_layer']}
    report['recordings'].append(per)
    print(item['recording'],len(annotated),dict(counts),per['human_evidence'],flush=True)
(OUT/'all-selected.json').write_text(json.dumps(allrows,ensure_ascii=False,indent=2)+'\n')
for name,predicate in [('reference-source-controls.json',lambda r:r['reference_control']['counterexample_candidate']),
                       ('human-source-controls.json',lambda r:r['confirmation']['status']=='supports_source')]:
    (OUT/name).write_text(json.dumps([r for r in allrows if predicate(r)],ensure_ascii=False,indent=2)+'\n')
# Existing Dec-2024 exam instructions are a separate reference, never
# silently substituted for the six primary texts or reused across recordings.
supplement_path = ROOT/'input/source-text1/2024年12月日语N2听力-考试说明补充.md'
supplement = compare_selected_reference([r for r in allrows if r['recording']=='2024-12'],
                                        supplement_path.read_text(encoding='utf-8-sig'))
for r in supplement:
    r['reference_path'] = str(supplement_path)
    r['reference_source_type'] = 'existing_2024_exam_instruction_supplement_only'
(OUT/'2024-supplementary-reference-controls.json').write_text(json.dumps(supplement,ensure_ascii=False,indent=2)+'\n')
report['supplementary_reference'] = {
    'path':str(supplement_path),'sha256':hashlib.sha256(supplement_path.read_bytes()).hexdigest(),
    'scope':'Existing 2024 exam supplement, only compared against 2024 decisions; not merged into primary table',
    'statuses':dict(Counter(r['reference_control']['status'] for r in supplement))}
report['reference_version_note'] = ('Current Dec-2025 reference line49 says 前年. Earlier saved human review cited 昨年 at line52. '
                                    'The provenance of this text/version discrepancy was not traced here; current agreement '
                                    'is not independent new evidence. Human confirmation 前年 is retained separately.')
report['implementation_sha256']={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in [
    'experiments/audit_accepted_homophones.py','src/jp_learning_platform/homophone_confirmation_layer.py',
    'src/jp_learning_platform/homophone_reference_diff.py','src/jp_learning_platform/homophone_artifact_mode.py',
    'src/jp_learning_platform/homophone_shadow_replay.py']}
report['driver_sha256']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
(OUT/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
fields=['recording','segment','sentence_index','target_start','target_end','original','selected','applied',
        'reference_status','human_evidence_status','surface_relation','original_sentence','reference_path']
with (OUT/'controls.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
    for r in allrows:
        w.writerow({**{k:r[k] for k in fields if k in r},'reference_status':r['reference_control']['status'],
                    'human_evidence_status':r['confirmation']['status'],
                    'surface_relation':r['reference_control']['surface_relation']})
