"""Capture current lexical evidence, without scoring or filtering candidates."""
import hashlib
import inspect
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'src'))
from sudachipy import dictionary,tokenizer
from jp_learning_platform.infrastructure.homophone_resolver import (
    SudachiReadingAnalyzer,_compatible_part_of_speech,_inflection_class)
from jp_learning_platform.infrastructure.analysis_environment import sudachi_environment_identity

OUT=Path(__file__).resolve().parent
input_path=ROOT/'data/diagnostic_records/2026-11-09/selected-reference-controls-v1/all-selected.json'
rows=json.loads(input_path.read_text())
lexicon=dictionary.Dictionary();tokens=lexicon.create();analyzer=SudachiReadingAnalyzer()
def payload(m):
    return {'surface':m.surface(),'reading':m.reading_form(),'dictionary_form':m.dictionary_form(),
            'normalized_form':m.normalized_form(),'part_of_speech':list(m.part_of_speech()),
            'is_oov':m.is_oov(),'dictionary_id':m.dictionary_id(),
            'start':m.begin(),'end':m.end()}
def inspect_surface(surface,context=None,start=None):
    standalone=[payload(m) for m in tokens.tokenize(surface,tokenizer.Tokenizer.SplitMode.C)]
    result={'surface':surface,'whole_surface_lookup':[payload(m) for m in lexicon.lookup(surface)],
            'standalone_tokens':standalone,
            'single_known_standalone_token':len(standalone)==1 and not standalone[0]['is_oov']}
    if context is not None:
        end=start+len(surface)
        overlapping=[payload(m) for m in tokens.tokenize(context,tokenizer.Tokenizer.SplitMode.C)
                     if m.begin()<end and m.end()>start]
        result.update(context=context,target_range=[start,end],context_target_tokens=overlapping,
                      single_exact_known_context_token=(len(overlapping)==1 and overlapping[0]['start']==start
                                                        and overlapping[0]['end']==end and not overlapping[0]['is_oov']))
    return result
pairs=[]
for row in rows:
    text,lo,hi=row['original_sentence'],row['target_start'],row['target_end']
    assert text[lo:hi]==row['original']
    candidate_text=text[:lo]+row['selected']+text[hi:]
    a=analyzer.analyze_single_token(row['original']);b=analyzer.analyze_single_token(row['selected'])
    pair={'recording':row['recording'],'segment':row['segment'],'original':inspect_surface(row['original'],text,lo),
          'candidate':inspect_surface(row['selected'],candidate_text,lo),
          'reference_control_status':row['reference_control']['status'],
          'human_evidence_status':row['confirmation']['status'],
          'already_applied_in_saved_stage':row['applied']}
    pair['current_pos_compatible']=_compatible_part_of_speech(a.part_of_speech,b.part_of_speech) if a and b else None
    pair['equal_noun_subtype']=(a.part_of_speech[2]==b.part_of_speech[2]
                              if a and b and a.part_of_speech[0]==b.part_of_speech[0]=='名詞' else None)
    pair['equal_inflection_class']=(_inflection_class(a.part_of_speech)==_inflection_class(b.part_of_speech)
                                   if a and b and a.part_of_speech[0] in {'動詞','形容詞'}
                                   and b.part_of_speech[0] in {'動詞','形容詞'} else None)
    pairs.append(pair)
controls=[inspect_surface(s) for s in ['情報処理','参加者名簿','読み上げ','打ち合わせ','読んだ','買った','おかげ']]
prior_path=ROOT/'output/homophone-scoring-readonly-2018/diagnostic.json'
prior=None
if prior_path.exists():
    old=json.loads(prior_path.read_text())
    case=next(c for c in old['cases'] if c.get('original')=='方法' and c.get('candidate')=='法法')
    prior={'path':str(prior_path),'sha256':hashlib.sha256(prior_path.read_bytes()).hexdigest(),
           'candidate_sudachi':case['forms']['法法']['sudachi'],
           'generation':case.get('generation'),'scope':'Saved earlier observation only; no scoring rerun or historical dictionary identity proof'}
report={'scope':'Current dictionary/morphology evidence on 22 saved policy selections plus constructed text controls; '
                'not word correctness or correction-effectiveness. No masked LM scoring, inference on audio or application. '
                'Dictionary entries are not semantic/context validity. Controls are not independent samples or evidence '
                'that the current single-morpheme generator supports multi-morpheme targets.',
        'sudachi_environment':sudachi_environment_identity(),'dictionary_configuration':'dictionary.Dictionary() default; SplitMode.C',
        'selected_input_sha256':hashlib.sha256(input_path.read_bytes()).hexdigest(),'pairs':pairs,'scope_controls':controls,
        'prior_observation':prior,'python':sys.version,'driver_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'resolver_source_sha256':hashlib.sha256(Path(inspect.getsourcefile(SudachiReadingAnalyzer)).read_bytes()).hexdigest(),
        'decision':'Do not add a dictionary-membership/single-known-token gate to address the motivating cases. '
                   'Do not tighten noun subtype or conjugation class based on these development examples. '
                   'No production rule, threshold or application setting changed.'}
(OUT/'evidence.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
lexicon.close()
print('Pairs:',len(pairs),'candidate one known token:',sum(p['candidate']['single_known_standalone_token'] for p in pairs))
for p in pairs:
    if p['original']['surface'] in {'方法','企画','懲戒','買える','読ん','先行'}:
        print(p['original']['surface'],'=>',p['candidate']['surface'],
              'lookup',bool(p['candidate']['whole_surface_lookup']),
              'known_single',p['candidate']['single_known_standalone_token'],
              'noun_subtype_equal',p['equal_noun_subtype'],'inflection_class_equal',p['equal_inflection_class'])
