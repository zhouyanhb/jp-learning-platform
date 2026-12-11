import json,hashlib,subprocess
from pathlib import Path
from jp_learning_platform.infrastructure.pipeline_cache import _sentence_from_payload
from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
root=Path.cwd()
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def rel(p):return str(Path(p).resolve().relative_to(root))
old=Path('output/display-short-piece-ablation-2026-11-08/manifest.json');m=json.loads(old.read_text())
allowed=['2010-07','2013-07','2018-07','2021-12','2023-12','2024-12','2025-07','2025-12'];assert m['allowed_recordings']==allowed
inputs=[];payloads={}
for x in m['inputs']:
 p=Path(x['path']);d=json.loads(p.read_text());assert sha(p)==x['sha256'];assert d['status']=='succeeded' and d['stage']=='word-normalization'
 sentences=[(seg['position'],i,s) for seg in d['context']['document']['segments'] for i,s in enumerate(seg.get('sentences',[]))]
 payloads[x['recording']]=sentences
 q=p.parent/'07_build.json';a=json.loads(q.read_text());assert a['stage']=='subtitle-builder' and a['status']=='succeeded'
 inputs.append(dict(recording=x['recording'],prebuilder_input=rel(p),sha256=sha(p),sentences=len(sentences),coverage=x['coverage'],historical_builder_output=rel(q),historical_output_sha256=sha(q),historical_cues=len(a['context']['document']['subtitles']),current_builder_output_status='not_generated_for_whole_recording'))
cases=[]
controls=json.load(open('data/diagnostic_records/2026-11-10/necessary-connection-change/withdrawn-candidate/candidate-controls.json'))['cases']
score=json.load(open('data/diagnostic_records/2026-11-10/known-boundary-score-audit/scores.json'))['cases']
seeds=[dict(recording='2018-07',text=score[0]['text'],role='M_candidate',target='ところも'),dict(recording='2023-12',text=score[1]['text'],role='M_candidate',target='他社')]
seeds += [dict(recording=x['recording'],text=x['sentence']['text'],role='C_candidate',expected_texts=x['expected_texts']) for x in controls]
builder=WordSubtitleBuilder()
for n,x in enumerate(seeds,1):
 matches=[z for z in payloads[x['recording']] if z[2]['text']==x['text']];assert len(matches)==1,(x['recording'],len(matches))
 segment,si,payload=matches[0];s=_sentence_from_payload(payload)
 cues=builder._display_cues(s,source_path=None)
 cc=[dict(local_cue_index=i+1,text=t,start_seconds=r.start_seconds,end_seconds=r.end_seconds,start_char=a,end_char=b) for i,(t,r,a,b) in enumerate(cues)]
 cuts=[dict(left_local_cue_index=i+1,offset=cc[i]['end_char'],left_end_seconds=cc[i]['end_seconds'],right_start_seconds=cc[i+1]['start_seconds'],left_text=cc[i]['text'],right_text=cc[i+1]['text']) for i in range(len(cc)-1)]
 item=dict(id=f'P{n:02}',recording=x['recording'],role=x['role'],membership_status='proposed_not_frozen',segment=segment,sentence_index=si,text=s.text,cues=cc,cuts=cuts)
 if 'target' in x:
  offset=s.text.index(x['target'])+len(x['target']);item['target_offset']=offset;item['target_exists']=any(c['offset']==offset for c in cuts);assert item['target_exists']
 else:item['matches_archived_expected_texts']=[c['text'] for c in cc]==x['expected_texts'];item['archived_expected_texts']=x['expected_texts']
 cases.append(item)
codepaths=['src/jp_learning_platform/infrastructure/word_subtitle_builder.py','src/jp_learning_platform/infrastructure/japanese_display_syntax.py']
out=dict(status='local_preparation_only_not_frozen_not_approved',date='2026-11-10',allowed_recordings=allowed,selection='reuse exact eight previously registered inputs; no search or reading of other recording outputs',source_manifest=str(old),source_manifest_sha256=sha(old),inputs=inputs,candidates=cases,code=dict(commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),file_sha256={p:sha(p) for p in codepaths},snapshot_status='not_created; required before actual trial',worktree_status=subprocess.check_output(['git','status','--short','--untracked-files=all'],text=True)),limits=['Only six known sentences reconstructed via current _display_cues with source_path=None; no audio loaded.','These are sentence-local text cut checks, not complete build-stage artifacts; global cue indexes and padded timings not generated.','Archived historical outputs are inventoried, not treated as current outputs.','No LLM, prompt execution, sampling, listening, or frozen M/C membership.','Before trial generate and hash complete current builder outputs with declared configuration; reverify memberships.'])
dest=Path('docs/cut-review-current-cuts-preparation-2026-11-10');dest.mkdir(exist_ok=True)
(dest/'registration.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
print([(x['recording'],x['sentences'],x['historical_cues']) for x in inputs])
for c in cases:print(c['id'],c['recording'],c['role'],c.get('target_exists'),c.get('matches_archived_expected_texts'),[x['offset'] for x in c['cuts']])
