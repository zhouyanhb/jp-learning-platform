import json
from pathlib import Path
from dataclasses import replace
import pytest
from jp_learning_platform.infrastructure.pipeline_cache import _context_from_payload
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _OwnedSentence,_remove_duplicate_question_label_tails
from jp_learning_platform.domain import TimeRange


def fixture():
 p=Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2025_07_duplicate_question_tail.json'
 c=_context_from_payload(json.loads(p.read_text()))
 entries=[_OwnedSentence(i,s) for i,g in enumerate(c.document.segments) for s in g.sentences]
 return c,entries


@pytest.mark.parametrize('mode',['supported','missing_score','voiced','long','no_edge','ordinal','no_run','different_digit','no_held_word','quantity_run','repeated_text'])
def test_duplicate_question_digit_requires_joint_evidence(mode):
 c,entries=fixture();i=next(i for i,e in enumerate(entries) if e.sentence.text.startswith('4一人'))
 s=entries[i].sentence;words=list(s.words)
 if mode=='missing_score':words[-1]=replace(words[-1],confidence=None)
 if mode=='voiced':words[-1]=replace(words[-1],confidence=.8)
 if mode=='different_digit':words[-1]=replace(words[-1],text='3')
 if mode=='no_held_word':words[-2]=replace(words[-2],time_range=TimeRange(words[-2].time_range.end_seconds-.15,words[-2].time_range.end_seconds))
 if mode=='long':words[-1]=replace(words[-1],time_range=TimeRange(words[-1].time_range.end_seconds-.06,words[-1].time_range.end_seconds))
 s=replace(s,words=tuple(words))
 if mode=='no_edge':s=replace(s,text=s.text.replace(' ',''),asr_boundary_word_indexes=())
 entries[i]=_OwnedSentence(entries[i].owner,s)
 if mode=='ordinal':entries[i+1]=_OwnedSentence(entries[i+1].owner,replace(entries[i+1].sentence,text=entries[i+1].sentence.text.replace('2番','2番目')))
 if mode=='quantity_run':
  for j in range(i-3,i+1):
   old=entries[j];new_words=tuple(w for w in old.sentence.words if w.text!='一')
   entries[j]=_OwnedSentence(old.owner,replace(old.sentence,text=old.sentence.text.replace('一',''),words=new_words,asr_boundary_word_indexes=tuple(1 if e==1 else e-1 for e in old.sentence.asr_boundary_word_indexes)))
  s=entries[i].sentence
  groups=tuple(replace(g,text=''.join(e.sentence.text for e in entries if e.owner==j),sentences=tuple(e.sentence for e in entries if e.owner==j)) for j,g in enumerate(c.document.segments))
  c=replace(c,document=replace(c.document,segments=groups))
 if mode=='repeated_text':c=replace(c,document=replace(c.document,segments=c.document.segments+(c.document.segments[entries[i].owner],)))
 if mode=='no_run':entries=entries[i:];i=0
 updated,decisions=_remove_duplicate_question_label_tails(entries,c.document.segments,SudachiMorphologicalAnalyzer())
 if mode=='supported':
  assert updated[i].sentence.text=='4一人で旅をする良さ'
  assert len(decisions)==1
  assert updated[i+1].sentence==entries[i+1].sentence
 else:
  assert updated[i].sentence==s
  assert not decisions


def test_recorded_option_is_complete_after_existing_tail_repair_and_build():
 from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
 from jp_learning_platform.infrastructure.alignment_tail_repairer import AudioAlignmentTailRepairer
 from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseLearningWordNormalizer
 from jp_learning_platform.infrastructure.word_subtitle_builder import WordSubtitleBuilder
 from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest
 from jp_learning_platform.workflow.word_normalization_stage import WordNormalizationStage
 from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
 c,_=fixture()
 result=JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(
  SentenceBoundaryResolutionRequest(Path('missing.mp3'),Path('.'),'duplicate-tail-test',c.document.segments))
 assert sum(d.reason=='duplicate_next_question_label_tail' for d in result.decisions)==1
 repaired=AudioAlignmentTailRepairer(end_detector=lambda *args,**kwargs:1509.8).repair(Path('missing.mp3'),result.segments)
 target=next(d for d in repaired.decisions if d['text'].startswith('4一人'))
 assert target['word']=='さ'
 c=replace(c,document=replace(c.document,segments=repaired.segments))
 for stage in [WordNormalizationStage(JapaneseLearningWordNormalizer()),SubtitleBuilderStage(WordSubtitleBuilder())]:
  c=stage.run(c).context
 cues=[s.text for s in c.document.subtitles if 1506<s.time_range.start_seconds<1519]
 assert cues==['4一人で旅をする良さ']
