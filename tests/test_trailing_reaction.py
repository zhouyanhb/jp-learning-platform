import json
from pathlib import Path
from dataclasses import replace
import pytest
from jp_learning_platform.domain import Document,PipelineContext
from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
from jp_learning_platform.infrastructure.japanese_sentence_boundary_resolver import _trailing_reaction_boundary
from experiments.replay_turn_dataset import build_stages


def fixture():
    p=Path(__file__).parents[1]/'data/language_sentence_boundaries/n2_2025_07_trailing_reaction.json'
    return tuple(_segment_from_payload(s) for s in json.loads(p.read_text())['segments'])


def test_recorded_reaction_is_separated_without_losing_or_retiming_words(tmp_path):
    segments=fixture();c=PipelineContext('reaction',Document(Path('recorded.mp3'),segments),tmp_path)
    words=tuple(w for g in segments for s in g.sentences for w in s.words)
    for stage in build_stages(SudachiMorphologicalAnalyzer(),tmp_path):c=stage.run(c).context
    assert [s.text for g in c.document.segments for s in g.sentences]==[
        'それより見てよこの前髪','まあ','また思い切って短くしたわね']
    assert tuple(w for g in c.document.segments for s in g.sentences for w in s.words)==words
    assert not any('前髪' in s.text and 'まあ' in s.text for s in c.document.subtitles)
    assert any(s.text=='まあ' for s in c.document.subtitles)


def test_reaction_needs_original_boundary_hint():
    sentence=fixture()[0].sentences[0];a=SudachiMorphologicalAnalyzer()
    assert _trailing_reaction_boundary(sentence,11,a)
    assert not _trailing_reaction_boundary(replace(sentence,asr_boundary_word_indexes=()),11,a)


@pytest.mark.parametrize('left,reaction,expected',[
    ('見てよこの服','まあ',True),
    ('聞いてよその話','えっ',True),
    ('彼はその話','まあ',False),
    ('見てよこの服','まあいいか',False),
    ('見てよこの服','まあという声',False),
])
def test_reaction_rule_uses_structure_not_a_specific_haircut_sentence(left,reaction,expected):
    from jp_learning_platform.domain import Word,Sentence,TimeRange
    text=left+reaction
    words=tuple(Word(c,TimeRange(i*.1,(i+1)*.1)) for i,c in enumerate(text))
    sentence=Sentence(text,TimeRange(0,len(text)*.1),words=words,
                      asr_boundary_word_indexes=(len(left),))
    assert _trailing_reaction_boundary(sentence,len(left),SudachiMorphologicalAnalyzer()) is expected
