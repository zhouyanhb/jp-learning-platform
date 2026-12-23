from dataclasses import replace
from types import SimpleNamespace
from pathlib import Path
import pytest

from jp_learning_platform import __main__ as cli
from jp_learning_platform.domain import Document, PipelineContext, Subtitle, TimeRange
from jp_learning_platform.workflow.guarded_edge import (
    PairedAligner, GuardedEdgeStage, _Trace, _ObservedTiming, protect,
)
from jp_learning_platform.workflow.runtime import StageResult
from jp_learning_platform.workflow.subtitle_pipeline_runner import (
    _cumulative_stage_fingerprints, SubtitlePipelineRunner,
)
from jp_learning_platform.infrastructure.whisperx_aligner import WhisperXAlignerAdapter


def example(left='今日は風', right='が強い', split=2):
    def doc(a,b,end,start):
        return Document(Path('sample.wav'), subtitles=(
            Subtitle(1,'さて',TimeRange(0,1)),
            Subtitle(2,a,TimeRange(2,end)),
            Subtitle(3,b,TimeRange(start,9)),
            Subtitle(4,'そうですね',TimeRange(10,11))))
    text=left+right
    return doc(left,right,3,7),doc(text[:split],text[split:],2.9,6.8)


def mutate(doc,i,**changes):
    rows=list(doc.subtitles)
    rows[i]=replace(rows[i],**changes)
    return replace(doc,subtitles=tuple(rows))


@pytest.mark.parametrize('left,right,split',[
    ('はい明','日の予定です',2),('これは','資料の一覧です',4),
    ('説明は以上ですそれ','では質問をどうぞ',8)])
def test_only_inner_boundary_moves(left,right,split):
    old,trial=example(left,right,split)
    base=mutate(old,0,time_range=TimeRange(0,1.3))
    result,positions=protect(old,base,trial)
    assert positions==[1,2]
    assert result.subtitles[0] is base.subtitles[0]
    assert result.subtitles[3] is base.subtitles[3]
    assert result.subtitles[1:3]==trial.subtitles[1:3]


@pytest.mark.parametrize('index',[0,1,2])
def test_missing_either_margin_or_neighbor_vetoes(index):
    old,trial=example()
    with pytest.raises(ValueError):
        protect(old,old,trial,{index})


@pytest.mark.parametrize('fault',['gap','overlap','new_text','outer','layout','baseline','single','source'])
def test_unsafe_edit_rejected(fault):
    old,trial=example()
    base=old
    if fault=='gap':trial=mutate(trial,2,time_range=TimeRange(3.3,9))
    if fault=='overlap':trial=mutate(trial,2,time_range=TimeRange(2.8,9))
    if fault=='new_text':trial=mutate(trial,1,text='別の表現')
    if fault=='outer':trial=mutate(trial,1,time_range=TimeRange(1.9,3))
    if fault=='layout':trial=replace(trial,subtitles=trial.subtitles[:-1])
    if fault=='baseline':base=mutate(base,2,time_range=TimeRange(7.1,9))
    if fault=='single':trial=mutate(old,1,text='違います')
    if fault=='source':trial=replace(trial,source_path=Path('other.wav'))
    with pytest.raises(ValueError):
        protect(old,base,trial)


def test_optional_alignment_error_does_not_drop_baseline(monkeypatch):
    def retry(self,*args,**kwargs):
        if self.edge_retry:raise RuntimeError('model')
        return ('base',)
    monkeypatch.setattr(WhisperXAlignerAdapter,'_retry_split_words',retry)
    paired=PairedAligner('cpu')
    assert paired._retry_split_words((),[],(),None)==('base',)
    assert paired._proposal==()


def test_timing_tap_keeps_missing_indices(tmp_path):
    old,_=example()
    ctx=PipelineContext('test',old,tmp_path)
    trace=_Trace()
    fake=SimpleNamespace(name='timing',repair_shared_boundary=False,
                         run=lambda c:StageResult('timing',c,{'missing_windows':[0,2]}))
    result=_ObservedTiming(fake,trace).run(ctx)
    assert result.context is ctx and trace.missing=={0,2}


def test_cli_opt_in_and_cache_scope(tmp_path,monkeypatch):
    runners=[]
    def capture(self,request):
        runners.append(self)
        return SimpleNamespace(output_paths=[])
    monkeypatch.setattr(SubtitlePipelineRunner,'run',capture)
    from jp_learning_platform.workflow import automatic_subtitle_onset_stage as onset
    monkeypatch.setattr(onset,'check_automatic_subtitle_onset_dependencies',lambda:None)
    args=['transcribe',str(tmp_path/'sound.wav'),'--output-dir',str(tmp_path),
          '--enable-whisperx','--phonetic-subtitle-tail','--phonetic-shared-boundary']
    for flags in ([],['--guarded-edge-retry']):
        assert cli.main(args+flags)==0
    normal,trial=[r._stages() for r in runners]
    assert not any(isinstance(s,GuardedEdgeStage) for s in normal)
    assert isinstance(trial[-3],GuardedEdgeStage)
    assert trial[-3].paired is trial[1].aligner
    assert runners[1]._stages()[1].aligner is not trial[1].aligner
    def fp(stages):
        return _cumulative_stage_fingerprints('t',stages,audio_normalizer=None)
    a,b=fp(normal),fp(trial)
    assert a[0]==b[0] and a[1]!=b[1]
    assert b==fp(runners[1]._stages())
