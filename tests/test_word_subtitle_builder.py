from __future__ import annotations

from pathlib import Path
from dataclasses import dataclass

from jp_learning_platform.domain import LearningWord, Segment, Sentence, TimeRange, Word
from jp_learning_platform.infrastructure import WordSubtitleBuilder
from jp_learning_platform.infrastructure.japanese_word_normalizer import JapaneseMorpheme
from jp_learning_platform.infrastructure.pipeline_config import SubtitleDisplayConfig
from jp_learning_platform.workflow import SubtitleBuildRequest


def test_word_subtitle_builder_uses_sentence_text_and_timing() -> None:
    words = (
        Word(text="日本語", time_range=TimeRange(0.0, 0.5), confidence=0.9),
        Word(text="です", time_range=TimeRange(0.6, 1.0), confidence=0.8),
    )
    sentence = Sentence(
        text="日本語です。",
        time_range=TimeRange(0.0, 1.1),
        words=words,
    )
    segment = Segment(
        position=0,
        text="日本語です。",
        time_range=TimeRange(0.0, 1.1),
        sentences=(sentence,),
    )

    result = WordSubtitleBuilder().build(
        SubtitleBuildRequest(
            source_path=Path("audio.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(segment,),
        )
    )

    assert len(result.subtitles) == 1
    assert result.subtitles[0].index == 1
    assert result.subtitles[0].text == "日本語です。"
    assert result.subtitles[0].time_range == TimeRange(0.0, 1.1)


def test_word_subtitle_builder_falls_back_to_segment_text() -> None:
    segment = Segment(
        position=0,
        text="日本語です。",
        time_range=TimeRange(0.0, 1.1),
    )

    result = WordSubtitleBuilder().build(
        SubtitleBuildRequest(
            source_path=Path("audio.mp3"),
            working_directory=Path("work"),
            run_id="run-001",
            segments=(segment,),
        )
    )

    assert result.subtitles[0].text == "日本語です。"
    assert result.subtitles[0].time_range == TimeRange(0.0, 1.1)


def test_word_subtitle_builder_splits_long_sentence_at_learning_words() -> None:
    text = "日本語の長い文章を字幕として読みやすく分けます"
    unit_texts = ("日本語", "の", "長い", "文章", "を", "字幕", "として", "読みやすく", "分けます")
    learning_words: list[LearningWord] = []
    cursor = 0
    for index, unit_text in enumerate(unit_texts):
        end = cursor + len(unit_text)
        learning_words.append(
            LearningWord(
                unit_text,
                cursor,
                end,
                (),
                TimeRange(index, index + 1),
                True,
            )
        )
        cursor = end
    sentence = Sentence(
        text,
        TimeRange(0, len(unit_texts)),
        learning_words=tuple(learning_words),
    )
    segment = Segment(0, text, sentence.time_range, (sentence,))

    result = WordSubtitleBuilder(
        SubtitleDisplayConfig(max_chars=10, max_duration_seconds=4)
    ).build(
        SubtitleBuildRequest(
            Path("audio.mp3"), Path("work"), "run-001", (segment,)
        )
    )

    assert len(result.subtitles) > 1
    assert "".join(item.text for item in result.subtitles) == text
    assert all(len(item.text) <= 10 for item in result.subtitles)
    assert all(item.time_range.duration_seconds <= 4 for item in result.subtitles)
    assert tuple(item.index for item in result.subtitles) == tuple(
        range(1, len(result.subtitles) + 1)
    )
    assert all(
        left.time_range.end_seconds == right.time_range.start_seconds
        for left, right in zip(result.subtitles, result.subtitles[1:])
    )


def test_word_subtitle_builder_caps_anomalous_single_unit_display_time() -> None:
    learning_word = LearningWord(
        "休みましょう",
        0,
        6,
        (0,),
        TimeRange(0, 30),
    )
    word = Word("休みましょう", TimeRange(0, 30))
    sentence = Sentence(
        word.text,
        word.time_range,
        (word,),
        learning_words=(learning_word,),
    )
    segment = Segment(0, sentence.text, sentence.time_range, (sentence,))

    result = WordSubtitleBuilder().build(
        SubtitleBuildRequest(
            Path("audio.mp3"), Path("work"), "run-001", (segment,)
        )
    )

    assert result.subtitles[0].text == "休みましょう"
    assert result.subtitles[0].time_range == TimeRange(0, 10)


def test_word_subtitle_builder_does_not_split_off_terminal_particle() -> None:
    text = "どんなことに注意したらよいでしょうか"
    surfaces = ("どんな", "こと", "に", "注意", "し", "たら", "よい", "でしょう", "か")
    words = []
    cursor = 0
    for index, surface in enumerate(surfaces):
        end = cursor + len(surface)
        words.append(
            LearningWord(surface, cursor, end, (), TimeRange(index, index + 1), True)
        )
        cursor = end
    sentence = Sentence(
        text,
        TimeRange(0, len(surfaces)),
        learning_words=tuple(words),
    )
    segment = Segment(0, text, sentence.time_range, (sentence,))

    result = WordSubtitleBuilder(
        SubtitleDisplayConfig(max_chars=8, max_duration_seconds=4)
    ).build(SubtitleBuildRequest(Path("audio.mp3"), Path("work"), "run", (segment,)))

    assert "".join(item.text for item in result.subtitles) == text
    assert result.subtitles[-1].text.endswith("か")
    assert all(item.text != "か" for item in result.subtitles)


def test_word_subtitle_builder_keeps_dependency_together_when_no_safe_cut_fits() -> None:
    text = "資料をまとめるときに決めましょう"
    surfaces = ("資料", "を", "まとめる", "ときに", "決めましょう")
    words = []
    cursor = 0
    for index, surface in enumerate(surfaces):
        end = cursor + len(surface)
        words.append(
            LearningWord(surface, cursor, end, (), TimeRange(index, index + 1), True)
        )
        cursor = end
    sentence = Sentence(
        text,
        TimeRange(0, len(surfaces)),
        learning_words=tuple(words),
    )
    segment = Segment(0, text, sentence.time_range, (sentence,))

    result = WordSubtitleBuilder(
        SubtitleDisplayConfig(max_chars=8, max_duration_seconds=4)
    ).build(SubtitleBuildRequest(Path("audio.mp3"), Path("work"), "run", (segment,)))

    assert "".join(item.text for item in result.subtitles) == text
    assert any("ときに決めましょう" in item.text for item in result.subtitles)


@dataclass(frozen=True)
class _StaticAnalyzer:
    morphemes: tuple[JapaneseMorpheme, ...]

    def analyze(self, text: str) -> tuple[JapaneseMorpheme, ...]:
        return self.morphemes


def test_word_subtitle_builder_blocks_cut_after_dependent_morpheme() -> None:
    text = "資料をまとめるときに決めましょう"
    surfaces = ("資料", "を", "まとめる", "とき", "に", "決めましょう")
    words = []
    cursor = 0
    for index, surface in enumerate(surfaces):
        end = cursor + len(surface)
        words.append(
            LearningWord(surface, cursor, end, (), TimeRange(index, index + 1), True)
        )
        cursor = end
    sentence = Sentence(
        text,
        TimeRange(0, len(surfaces)),
        learning_words=tuple(words),
    )
    segment = Segment(0, text, sentence.time_range, (sentence,))
    analyzer = _StaticAnalyzer(
        (
            JapaneseMorpheme("資料", ("名詞", "普通名詞", "一般")),
            JapaneseMorpheme("を", ("助詞", "格助詞")),
            JapaneseMorpheme("まとめる", ("動詞", "一般")),
            JapaneseMorpheme("とき", ("名詞", "普通名詞", "副詞可能")),
            JapaneseMorpheme("に", ("助詞", "格助詞")),
            JapaneseMorpheme("決めましょう", ("動詞", "一般")),
        )
    )

    result = WordSubtitleBuilder(
        SubtitleDisplayConfig(max_chars=8, max_duration_seconds=4), analyzer
    ).build(SubtitleBuildRequest(Path("audio.mp3"), Path("work"), "run", (segment,)))

    assert "".join(item.text for item in result.subtitles) == text
    assert all(not item.text.endswith("ときに") for item in result.subtitles[:-1])


def test_word_subtitle_builder_preserves_punctuation_with_compact_learning_offsets() -> None:
    text = "資料を調べた上で、日本人にインタビューします。"
    surfaces = ("資料", "を", "調べた", "上で", "日本人", "に", "インタビュー", "します")
    units = []
    cursor = 0
    for index, surface in enumerate(surfaces):
        end = cursor + len(surface)
        units.append(
            LearningWord(surface, cursor, end, (), TimeRange(index, index + 1), True)
        )
        cursor = end
    sentence = Sentence(
        text,
        TimeRange(0, len(surfaces)),
        learning_words=tuple(units),
    )
    segment = Segment(0, text, sentence.time_range, (sentence,))

    result = WordSubtitleBuilder(
        SubtitleDisplayConfig(max_chars=8, max_duration_seconds=4),
        _StaticAnalyzer(
            (
                JapaneseMorpheme("資料", ("名詞", "普通名詞", "一般")),
                JapaneseMorpheme("を", ("助詞", "格助詞")),
                JapaneseMorpheme("調べ", ("動詞", "一般")),
                JapaneseMorpheme("た", ("助動詞",)),
                JapaneseMorpheme("上", ("名詞", "普通名詞", "副詞可能")),
                JapaneseMorpheme("で", ("助詞", "格助詞")),
                JapaneseMorpheme("、", ("補助記号", "読点")),
                JapaneseMorpheme("日本人", ("名詞", "普通名詞", "一般")),
                JapaneseMorpheme("に", ("助詞", "格助詞")),
                JapaneseMorpheme("インタビュー", ("名詞", "普通名詞", "一般")),
                JapaneseMorpheme("し", ("動詞", "非自立可能")),
                JapaneseMorpheme("ます", ("助動詞",)),
                JapaneseMorpheme("。", ("補助記号", "句点")),
            )
        ),
    ).build(SubtitleBuildRequest(Path("audio.mp3"), Path("work"), "run", (segment,)))

    assert "".join(item.text for item in result.subtitles) == text
    assert any("、" in item.text for item in result.subtitles)
    assert result.subtitles[-1].text.endswith("。")


def test_display_prefers_complete_clause_over_object_particle():
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    text = '食事は前払いだからレシートに買った時間が書いてありますよね出るときスタッフにそれを見せて券を受け取ってもらうようにするとか'
    analyzer = SudachiMorphologicalAnalyzer()
    units = []; cursor = 0
    for m in analyzer.analyze(text):
        end = cursor + len(m.surface)
        units.append(LearningWord(m.surface, cursor, end, (), TimeRange(cursor * .1, end * .1), True))
        cursor = end
    sentence = Sentence(text, TimeRange(0, len(text) * .1), learning_words=tuple(units))
    parts = WordSubtitleBuilder(analyzer=analyzer)._display_parts(sentence)
    assert tuple(text for text, _ in parts) == (
        '食事は前払いだからレシートに買った時間が書いてありますよね',
        '出るときスタッフにそれを見せて券を受け取ってもらうようにするとか',
    )
    assert parts[0][1].end_seconds == parts[1][1].start_seconds


def test_object_particle_boundary_is_soft_preference_with_fallback():
    from jp_learning_platform.infrastructure.word_subtitle_builder import _furthest_display_boundary
    boundaries = ((0, 0.), (2, 1.), (8, 2.), (14, 3.))
    assert _furthest_display_boundary(boundaries, 0, 10, 10,
        safe_boundary_indexes=(0, 2, 3), boundary_priorities={2: -1}) == 2
    assert _furthest_display_boundary(boundaries, 0, 14, 10,
        boundary_priorities={2: 2}) == 3  # Entire remainder fits.


def test_long_sentence_with_unaligned_terminal_punctuation_still_splits():
    text = '資料を確認しました。次の作業について皆さんに詳しく説明します。'
    analyzer = __import__('jp_learning_platform.infrastructure.japanese_word_normalizer',fromlist=['SudachiMorphologicalAnalyzer']).SudachiMorphologicalAnalyzer()
    units=[];cursor=0
    for m in analyzer.analyze(text):
        end=cursor+len(m.surface)
        if m.part_of_speech[0]!='補助記号':
            units.append(LearningWord(m.surface,cursor,end,(),TimeRange(cursor*.1,end*.1),True))
        cursor=end
    sentence=Sentence(text,TimeRange(0,len(text)*.1),learning_words=tuple(units))
    parts=WordSubtitleBuilder(SubtitleDisplayConfig(max_chars=20,max_duration_seconds=10))._display_parts(sentence)
    assert len(parts)>1
    assert ''.join(t for t,_ in parts)==text
    assert all(len(t)<=20 for t,_ in parts)


def test_brief_cue_padding_uses_only_available_gap_and_preserves_source_identity():
    from jp_learning_platform.domain import Subtitle
    from jp_learning_platform.infrastructure.word_subtitle_builder import _pad_brief_subtitles
    cues=(Subtitle(1,'うん',TimeRange(0,.15),source_sentence_index=0),
          Subtitle(2,'次の話です',TimeRange(1,2),source_sentence_index=1))
    padded=_pad_brief_subtitles(cues)
    assert padded[0].time_range==TimeRange(0,.65)
    assert padded[0].source_sentence_index==0
    contiguous=(cues[0],Subtitle(2,'次',TimeRange(.15,1),source_sentence_index=1))
    assert _pad_brief_subtitles(contiguous)==contiguous


def test_split_selection_avoids_a_tiny_final_piece_when_earlier_boundary_fits():
    from jp_learning_platform.infrastructure.word_subtitle_builder import _furthest_display_boundary
    boundaries=((0,0.),(20,2.),(30,3.7),(35,4.))
    assert _furthest_display_boundary(boundaries,0,32,10,
        boundary_priorities={1:0.,2:4.})==1


def test_recorded_n2_question_stays_one_complete_cue_through_writer(tmp_path):
    import json
    from dataclasses import replace
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger, LocalReadabilityOptimizer, DomainSubtitleValidator
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow.subtitle_merger_stage import SubtitleMergerStage
    from jp_learning_platform.workflow.readability_optimizer_stage import ReadabilityOptimizerStage
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage

    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_quote_question.json'
    segment = replace(_segment_from_payload(json.loads(fixture.read_text())['segment']), position=0)
    context = PipelineContext(run_id='display', working_directory=tmp_path,
                              document=Document(Path('audio.mp3'), (segment,)))
    stages = (SubtitleBuilderStage(WordSubtitleBuilder()), SubtitleDisplayNormalizationStage(),
              SubtitleMergerStage(ConservativeSubtitleMerger()),
              ReadabilityOptimizerStage(LocalReadabilityOptimizer()),
              SubtitleValidatorStage(DomainSubtitleValidator()),
              SubtitleWriterStage(ListeningJsonWriter(tmp_path)))
    for stage in stages:
        context = stage.run(context).context
    cues = json.loads((tmp_path / 'audio.json').read_text())['subtitles']
    assert len(cues) == 1
    assert cues[0]['text'] == segment.text
    assert cues[0]['start_char'] == 0 and cues[0]['end_char'] == len(segment.text)
    assert cues[0]['duration_seconds'] <= 10
    # The exception remains bounded: it cannot ignore a much smaller display
    # allowance or a duration limit shorter than the sentence.
    sentence = segment.sentences[0]
    for config in (SubtitleDisplayConfig(max_chars=30, max_duration_seconds=10),
                   SubtitleDisplayConfig(max_chars=42, max_duration_seconds=6)):
        parts = WordSubtitleBuilder(config=config)._display_cues(sentence)
        assert len(parts) > 1
        assert ''.join(part[0] for part in parts) == segment.text


def test_embedded_subject_detection_requires_a_marked_nominal_modifier():
    from jp_learning_platform.infrastructure.japanese_display_syntax import DependencyToken
    from jp_learning_platform.infrastructure.word_subtitle_builder import _has_embedded_subject_clause
    marked = (DependencyToken(0, 2, 3, 5, 'nsubj', 'NOUN'),
              DependencyToken(3, 5, 6, 8, 'acl', 'VERB'),
              DependencyToken(5, 6, 3, 5, 'mark', 'PART'),
              DependencyToken(6, 8, 6, 8, 'ROOT', 'NOUN'))
    assert _has_embedded_subject_clause(marked)
    assert not _has_embedded_subject_clause(tuple(token for token in marked if token.relation != 'mark'))
    assert not _has_embedded_subject_clause(tuple(token for token in marked if token.relation != 'nsubj'))


def test_recorded_n2_contact_sentence_cuts_after_complete_clause():
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_contact_clause.json'
    segment = _segment_from_payload(json.loads(fixture.read_text())['segment'])
    sentence = next(s for s in segment.sentences if 'ここに連絡すれば' in s.text)
    parts = WordSubtitleBuilder()._display_cues(sentence)
    assert [p[0].strip() for p in parts] == [
        'ここに連絡すれば履歴書の提出とかボランティア活動の日時の調整について 返信が来るそうですから',
        '連絡してください',
    ]
    assert ''.join(p[0] for p in parts) == sentence.text
    assert all(p[1].duration_seconds <= 10 for p in parts)


def test_recorded_n2_reported_question_remains_one_cue():
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_reported_question.json'
    segment = _segment_from_payload(json.loads(fixture.read_text())['segment'])
    sentence = next(s for s in segment.sentences if 'リーさんこの間' in s.text)
    parts = WordSubtitleBuilder()._display_cues(sentence)
    assert len(parts) == 1
    assert parts[0][0] == sentence.text
    assert parts[0][3] == len(sentence.text)
    assert parts[0][1].duration_seconds <= 10


def test_recorded_complete_clause_and_enumeration_display_boundaries():
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    directory = Path(__file__).parents[1] / 'data/subtitle_display_regressions'
    def parts(name, needle):
        segment = _segment_from_payload(json.loads((directory / name).read_text())['segment'])
        sentence = next(s for s in segment.sentences if needle in s.text)
        result = WordSubtitleBuilder()._display_cues(sentence)
        assert ''.join(part[0] for part in result) == sentence.text
        assert all(part[1].duration_seconds <= 10 for part in result)
        return [part[0] for part in result]

    presentation = parts('n2_2024_presentation_clause.json', '資料を作るときは大きめ')
    assert len(presentation) == 2
    assert presentation[0].endswith('よく言われますが')
    assert presentation[1].startswith('まずは聞き手の立場')
    enumeration = parts('n2_2024_enumeration_clause.json', '会議室の電気をつけっぱなし')
    assert len(enumeration) == 3
    assert enumeration[0].endswith('とか、')
    assert enumeration[1].endswith('とか')


def test_recorded_embedded_process_sentence_stays_intact():
    import json
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_embedded_process.json'
    segment = _segment_from_payload(json.loads(fixture.read_text())['segment'])
    sentence = next(s for s in segment.sentences if '頭に浮かんだアイデア' in s.text)
    parts = WordSubtitleBuilder()._display_cues(sentence)
    assert len(parts) == 1
    assert parts[0][0] == sentence.text
    assert parts[0][1].duration_seconds <= 10


def test_recorded_parallel_clauses_survive_merger_and_writer(tmp_path):
    import json
    from dataclasses import replace
    from jp_learning_platform.domain import Document, PipelineContext
    from jp_learning_platform.infrastructure.pipeline_cache import _segment_from_payload
    from jp_learning_platform.infrastructure.listening_json_writer import ListeningJsonWriter
    from jp_learning_platform.infrastructure.subtitle_quality import ConservativeSubtitleMerger, LocalReadabilityOptimizer, DomainSubtitleValidator
    from jp_learning_platform.workflow.subtitle_builder_stage import SubtitleBuilderStage
    from jp_learning_platform.workflow.subtitle_display_normalization_stage import SubtitleDisplayNormalizationStage
    from jp_learning_platform.workflow.subtitle_merger_stage import SubtitleMergerStage
    from jp_learning_platform.workflow.readability_optimizer_stage import ReadabilityOptimizerStage
    from jp_learning_platform.workflow.subtitle_validator_stage import SubtitleValidatorStage
    from jp_learning_platform.workflow.subtitle_writer_stage import SubtitleWriterStage
    fixture = Path(__file__).parents[1] / 'data/subtitle_display_regressions/n2_2024_parallel_clauses.json'
    segment = replace(_segment_from_payload(json.loads(fixture.read_text())['segment']), position=0)
    context = PipelineContext(run_id='clauses', working_directory=tmp_path,
                              document=Document(Path('audio.mp3'), (segment,)))
    stages = (SubtitleBuilderStage(WordSubtitleBuilder()), SubtitleDisplayNormalizationStage(),
              SubtitleMergerStage(ConservativeSubtitleMerger()),
              ReadabilityOptimizerStage(LocalReadabilityOptimizer()),
              SubtitleValidatorStage(DomainSubtitleValidator()), SubtitleWriterStage(ListeningJsonWriter(tmp_path)))
    for stage in stages:
        context = stage.run(context).context
    cues = json.loads((tmp_path / 'audio.json').read_text())['subtitles']
    text = [cue['text'] for cue in cues]
    start = next(i for i, value in enumerate(text) if value.startswith('仕事があるので'))
    assert text[start:start + 3] == ['仕事があるので集中して一気に作ることは難しいし',
                                   'うまくできないとストレスになることもあるんですけど',
                                   'やっぱり楽しいですね']
