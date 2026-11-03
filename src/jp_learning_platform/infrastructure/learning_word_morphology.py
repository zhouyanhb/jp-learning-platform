"""Morphological description of a learning word: lemma candidates, reading, POS.

The learning-word normalizer decides *where* the units are. This module only
describes a unit from the morphemes that make it up, so it never changes unit
boundaries. When the morphemes cannot be matched to the unit exactly the
description is empty instead of guessed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from jp_learning_platform.domain.models import LearningMorpheme

_FUNCTIONAL = frozenset({"助詞", "助動詞", "補助記号", "空白"})
_AFFIX = frozenset({"接頭辞", "接尾辞"})
_NON_INDEPENDENT = "非自立可能"


@dataclass(frozen=True, slots=True)
class PositionedMorpheme:
    """A morpheme with its offsets in whitespace-stripped sentence text."""

    surface: str
    start: int
    end: int
    part_of_speech: tuple[str, ...]
    dictionary_form: str
    reading: str


@dataclass(frozen=True, slots=True)
class LearningWordMorphology:
    reading: str = ""
    part_of_speech: tuple[str, ...] = ()
    lemma_candidates: tuple[str, ...] = ()
    morphemes: tuple[LearningMorpheme, ...] = ()


def describe_learning_word(
    text: str,
    start: int,
    end: int,
    sentence_morphemes: Sequence[PositionedMorpheme],
) -> LearningWordMorphology:
    """Describe the unit ``text`` occupying ``[start, end)``.

    Returns an empty description unless the sentence morphemes inside the span
    tile the unit text exactly.
    """
    inside = tuple(
        item for item in sentence_morphemes if item.start >= start and item.end <= end
    )
    if not inside or inside[0].start != start or inside[-1].end != end:
        return LearningWordMorphology()
    if any(a.end != b.start for a, b in zip(inside, inside[1:])):
        return LearningWordMorphology()
    if "".join(item.surface for item in inside) != text:
        return LearningWordMorphology()

    morphemes = tuple(
        LearningMorpheme(
            surface=item.surface,
            start_char=item.start,
            end_char=item.end,
            part_of_speech=item.part_of_speech,
            lemma=item.dictionary_form or item.surface,
            reading=item.reading,
        )
        for item in inside
    )
    readings = tuple(item.reading for item in inside)
    reading = (
        "".join(readings)
        if all(readings) and not any(_reading_unreliable(i) for i in inside)
        else ""
    )
    head = _head(inside)
    return LearningWordMorphology(
        reading=reading,
        part_of_speech=head.part_of_speech,
        lemma_candidates=_lemma_candidates(inside),
        morphemes=morphemes,
    )


def _reading_unreliable(item: PositionedMorpheme) -> bool:
    """Numerals and counters: concatenated morpheme readings are wrong.

    Sudachi reads 30分 as サンレイフン because digits, the counter and sound
    changes (サンジュッ・プン) are not composable per morpheme. The reading is
    left empty so a client shows "unconfirmed" instead of a wrong reading.
    """
    return (
        any(character.isdigit() for character in item.surface)
        or item.part_of_speech[:2] == ("名詞", "数詞")
        or (
            _major(item) == "接尾辞"
            and len(item.part_of_speech) > 2
            and item.part_of_speech[2] == "助数詞"
        )
    )


def _major(item: PositionedMorpheme) -> str:
    return item.part_of_speech[0] if item.part_of_speech else ""


def _is_non_independent(item: PositionedMorpheme) -> bool:
    return (
        _major(item) in {"動詞", "形容詞"}
        and len(item.part_of_speech) > 1
        and item.part_of_speech[1] == _NON_INDEPENDENT
    )


def _core_span(items: tuple[PositionedMorpheme, ...]) -> tuple[PositionedMorpheme, ...]:
    """Leading run of morphemes that carry the lexical meaning."""
    span: list[PositionedMorpheme] = []
    for item in items:
        major = _major(item)
        if major in _FUNCTIONAL:
            break
        if _is_non_independent(item):
            lexical = [i for i in span if _major(i) not in _AFFIX]
            if lexical and _major(lexical[-1]) != "名詞":
                break
        span.append(item)
    return tuple(span)


def _head(items: tuple[PositionedMorpheme, ...]) -> PositionedMorpheme:
    for item in _core_span(items):
        if _major(item) not in _AFFIX:
            return item
    return items[0]


def _form(item: PositionedMorpheme) -> str:
    return item.dictionary_form or item.surface


def _lemma_candidates(items: tuple[PositionedMorpheme, ...]) -> tuple[str, ...]:
    span = _core_span(items)
    if not span:
        # Purely functional unit (particles, auxiliaries): no lexical core.
        if len(items) == 1:
            return (_form(items[0]),)
        return ("".join(item.surface for item in items),)
    candidates: list[str] = []
    prefixed_predicate = _major(span[0]) in _AFFIX and _major(span[-1]) in {"動詞", "形容詞"}
    if len(span) > 1 and not prefixed_predicate:
        candidates.append("".join(i.surface for i in span[:-1]) + _form(span[-1]))
    lexical_count = sum(1 for i in span if _major(i) not in _AFFIX)
    for item in span:
        if _major(item) in _AFFIX or (_is_non_independent(item) and lexical_count > 1):
            continue
        candidates.append(_form(item))
    if not candidates:
        candidates.append("".join(i.surface for i in span[:-1]) + _form(span[-1]))
    return tuple(dict.fromkeys(candidate for candidate in candidates if candidate))
