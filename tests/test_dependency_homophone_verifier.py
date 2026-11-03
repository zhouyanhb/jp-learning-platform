from dataclasses import dataclass
from jp_learning_platform.infrastructure.japanese_display_syntax import DependencyToken
from jp_learning_platform.infrastructure.dependency_homophone_verifier import DependencyHomophoneVerifier
from jp_learning_platform.infrastructure.homophone_resolver import HomophoneTarget


@dataclass
class Syntax:
    change_role: bool = False
    def analyze_dependencies(self,text):
        return (DependencyToken(0,1,2,3,'nsubj','NOUN'),
                DependencyToken(1,2,0,1,'case','ADP'),
                DependencyToken(2,3,2,3,'ROOT','NOUN' if self.change_role and text.endswith('丙') else 'VERB'))


@dataclass
class Scores:
    original: float | None=.1
    candidate: float | None=.4
    def score_for(self,text,target,replacement):
        return self.candidate if text.endswith('丙') else self.original


def verify(syntax=None,scores=None):
    return DependencyHomophoneVerifier(syntax_analyzer=syntax or Syntax()).verify(
        '甲が乙',HomophoneTarget('乙','よみ',(),2,3),'丙',scores or Scores())


def test_grammar_preserved_and_neighbour_context_improved():
    result=verify()
    assert result.accepted and result.context_ratio==4
    assert result.evidence[0].startswith('nsubj:甲:')


def test_missing_or_weak_scores_preserve_original_for_review():
    assert not verify(scores=Scores(.1,.11)).accepted
    assert verify(scores=Scores(None,.4)).reason=='missing_dependency_context_score'


def test_changed_dependency_role_is_rejected_even_with_high_model_score():
    assert verify(syntax=Syntax(True)).reason=='dependency_role_changed'
