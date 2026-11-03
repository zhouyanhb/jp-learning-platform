from pathlib import Path
from jp_learning_platform.domain import Segment,Sentence,Word,TimeRange,LearningWord
from jp_learning_platform.infrastructure.alignment_tail_repairer import AudioAlignmentTailRepairer


def segment(end=12.):
    words=(Word('増や',TimeRange(0,.4)),Word('す',TimeRange(.4,end)))
    sentence=Sentence('増やす',TimeRange(0,end),words=words,
        learning_words=(LearningWord('増やす',0,3,(0,1),TimeRange(0,end)),))
    return Segment(0,sentence.text,sentence.time_range,(sentence,))


def test_audio_supported_final_word_repair_rebuilds_sentence_and_invalidates_learning_times():
    original=segment()
    result=AudioAlignmentTailRepairer(end_detector=lambda *a,**k: .9).repair(Path('a.wav'),(original,))
    repaired=result.segments[0].sentences[0]
    assert repaired.words[-1].time_range.end_seconds==.9
    assert repaired.time_range.end_seconds==.9
    assert not repaired.learning_words
    assert original.sentences[0].words[-1].time_range.end_seconds==12
    assert result.decisions[0]['original_end_seconds']==12


def test_no_audio_evidence_or_normal_word_keeps_timing_unchanged():
    assert AudioAlignmentTailRepairer(end_detector=lambda *a,**k: None).repair(Path('a'),(segment(),)).segments==(segment(),)
    def unexpected(*a,**k):raise AssertionError('normal word should not be checked')
    assert not AudioAlignmentTailRepairer(end_detector=unexpected).repair(Path('a'),(segment(.6),)).decisions
