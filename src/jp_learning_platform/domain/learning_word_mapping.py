"""Map learning words onto subtitle cues.

``LearningWord`` offsets count characters of the sentence text with all
whitespace removed ("compact" offsets). ``Subtitle`` offsets count Unicode code
points of the sentence text exactly as stored ("raw" offsets). This module
converts between the two and answers which learning words a cue shows.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import unicodedata

from jp_learning_platform.domain.models import LearningWord, Subtitle


def _raw_positions(sentence_text: str) -> tuple[int, ...]:
    """Raw index of every non-whitespace character, in order."""
    return tuple(
        index for index, character in enumerate(sentence_text) if not character.isspace()
    )


def learning_word_source_range(
    sentence_text: str,
    word: LearningWord,
    raw_positions: tuple[int, ...] | None = None,
) -> tuple[int, int] | None:
    """Raw ``[start, end)`` of ``word`` in ``sentence_text``.

    Returns ``None`` when the word lies outside the sentence text. Whitespace
    inside the word is included; whitespace around it is not.
    """
    positions = _raw_positions(sentence_text) if raw_positions is None else raw_positions
    if word.end_char > len(positions):
        return None
    return positions[word.start_char], positions[word.end_char - 1] + 1


@dataclass(frozen=True, slots=True)
class SubtitleLearningWords:
    """Learning words shown by one cue, as indexes into the sentence's words.

    ``partial`` lists the subset that continues into a neighbouring cue.
    """

    indexes: tuple[int, ...] = ()
    partial: tuple[int, ...] = ()
    clickable: tuple[int, ...] = ()


def _is_clickable_learning_word(word: LearningWord) -> bool:
    """Offer lexical units, including particles and numerals, for lookup.

    Exam labels identified as structure and standalone punctuation/symbol units
    remain in the mapping but are not clickable. A missing lemma does not make
    a lexical unit unclickable: the UI can show morphology or no-result state.
    """
    return not word.is_structure and any(
        unicodedata.category(character)[0] in {"L", "M", "N"}
        for character in word.text
    )


def learning_words_in_range(
    sentence_text: str,
    learning_words: Sequence[LearningWord],
    start_char: int,
    end_char: int,
) -> SubtitleLearningWords:
    positions = _raw_positions(sentence_text)
    indexes: list[int] = []
    partial: list[int] = []
    for index, word in enumerate(learning_words):
        source = learning_word_source_range(sentence_text, word, positions)
        if source is None:
            continue
        start, end = source
        if end <= start_char or start >= end_char:
            continue
        indexes.append(index)
        if start < start_char or end > end_char:
            partial.append(index)
    clickable = tuple(i for i in indexes if _is_clickable_learning_word(learning_words[i]))
    return SubtitleLearningWords(tuple(indexes), tuple(partial), clickable)


def subtitle_learning_words(
    subtitle: Subtitle,
    sentence_text: str,
    learning_words: Sequence[LearningWord],
) -> SubtitleLearningWords:
    if not subtitle.has_source_range:
        return SubtitleLearningWords()
    return learning_words_in_range(
        sentence_text, learning_words, subtitle.start_char, subtitle.end_char
    )


__all__ = [
    "SubtitleLearningWords",
    "learning_word_source_range",
    "learning_words_in_range",
    "subtitle_learning_words",
]
