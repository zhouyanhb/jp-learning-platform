import json
from pathlib import Path
import pytest
from jp_learning_platform.infrastructure.pipeline_cache import _context_from_payload
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import JapaneseSentenceBoundaryResolver
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.workflow import SentenceBoundaryResolutionRequest
from jp_learning_platform.domain import Word,Sentence,Segment,TimeRange


def resolve(segments):
 return JapaneseSentenceBoundaryResolver(morphological_analyzer=SudachiMorphologicalAnalyzer()).resolve(SentenceBoundaryResolutionRequest(Path('missing.mp3'),Path('.'),'ownership',segments))


def test_recorded_tail_numbers_belong_to_next_option_and_header_is_separate():
 p=Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2025_07_number_ownership.json'
 c=_context_from_payload(json.loads(p.read_text()));result=resolve(c.document.segments)
 texts=[s.text for g in result.segments for s in g.sentences]
 assert texts[-4:]==['2木の色が変化する理由','3木の家具の魅力','4タグを長く使う方法','3番']
 assert ''.join(''.join(s.text.split()) for g in c.document.segments for s in g.sentences)==''.join(''.join(t.split()) for t in texts)


@pytest.mark.parametrize('texts',[
 ['1冊の本を読みます','2冊の本を読みます','3冊の本を読みます'],
 ['1人が話します','2人が話します','3人が話します'],
 ['1番目の席です','2番目の席です','3番目の席です'],
 ['1色の布です','2色の布です','3色の布です'],
])
def test_quantities_are_not_reassigned_as_option_numbers(texts):
 segments=[]
 for i,text in enumerate(texts):
  words=tuple(Word(ch,TimeRange(i*10+j*.05,i*10+(j+1)*.05)) for j,ch in enumerate(text))
  sen=Sentence(text,TimeRange(i*10,i*10+len(text)*.05),words)
  segments.append(Segment(i,text,sen.time_range,(sen,)))
 result=resolve(tuple(segments));assert [s.text for g in result.segments for s in g.sentences]==texts


def test_unanchored_partial_sequence_is_not_repaired_by_guessing():
 p=Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2025_07_number_ownership.json'
 c=_context_from_payload(json.loads(p.read_text()))
 segments=tuple(g for g in c.document.segments if not any(s.text.startswith('1傷') for s in g.sentences))
 original=[''.join(s.text.split()) for g in segments for s in g.sentences]
 result=resolve(segments)
 assert [''.join(s.text.split()) for g in result.segments for s in g.sentences]==original
