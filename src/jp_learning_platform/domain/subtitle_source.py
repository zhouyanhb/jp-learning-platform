"""Source-text tracking helpers for display subtitles.

A display cue is a contiguous slice of one linguistic sentence. The pipeline
guarantees a *concatenation invariant*: for every sentence, the cues cut from
it tile the sentence text exactly (first cue starts at 0, every cue starts
where the previous one ended, the last cue ends at the end of the sentence),
so joining the source slices reproduces the sentence text with nothing lost,
duplicated or reordered.

Display text may differ in whitespace and explicit presentation punctuation.
Protected numeric/word punctuation, symbols and non-whitespace controls remain
significant. Source slices themselves must reproduce the original text exactly.
"""

from __future__ import annotations

from collections.abc import Iterable

from jp_learning_platform.domain.models import Segment, Subtitle

# Only known display punctuation may be ignored. Symbols, hyphens, control
# characters and format characters (including emoji joiners) remain semantic.
_PRESENTATION_PUNCTUATION = frozenset("、。，．,.？！?!…‥「」『』“”‘’\"'()（）[]［］【】〈〉《》")


def is_presentation_punctuation(text: str, index: int) -> bool:
    character = text[index]
    if character not in _PRESENTATION_PUNCTUATION:
        return False
    left = text[index - 1] if index else ""
    right = text[index + 1] if index + 1 < len(text) else ""
    # Preserve decimal/grouping punctuation, including at a cue edge, and
    # dots inside Latin identifiers, domains and version numbers.
    if character in ".．,，" and (left.isdecimal() or right.isdecimal()):
        return False
    if character in ".．" and left.isascii() and right.isascii() and left.isalnum() and right.isalnum():
        return False
    if character in "'’" and left.isalnum() and right.isalnum():
        return False
    return True


def source_sentence_texts(segments: Iterable[Segment]) -> tuple[str, ...]:
    """Return the text of every source sentence, indexed like cues refer to it.

    ``Subtitle.source_sentence_index`` counts sentences across the whole
    document in order. A segment that carries no sentences contributes one
    synthetic sentence made from the segment text, matching how the subtitle
    builder treats it.
    """
    texts: list[str] = []
    for segment in segments:
        if segment.sentences:
            texts.extend(sentence.text for sentence in segment.sentences)
        else:
            texts.append(segment.text)
    return tuple(texts)


def lexical_text(text: str) -> str:
    """Compare speech text while tolerating only presentation changes.

    Numeric punctuation, apostrophes inside words, symbols and non-whitespace
    controls are retained. This is a display-integrity check, not a detector
    for every possible semantic change in punctuation.
    """
    return "".join(
        character for index, character in enumerate(text)
        if not character.isspace() and not is_presentation_punctuation(text, index)
    )


def subtitle_source_slice(
    subtitle: Subtitle,
    sentence_texts: tuple[str, ...],
) -> str | None:
    """Return the source slice a cue points at, or ``None`` if it is unusable."""
    if not subtitle.has_source_range:
        return None
    index = subtitle.source_sentence_index
    if index is None or not 0 <= index < len(sentence_texts):
        return None
    text = sentence_texts[index]
    if subtitle.end_char > len(text):
        return None
    return text[subtitle.start_char : subtitle.end_char]


def matches_source_slice(display_text: str, source_slice: str) -> bool:
    """Whether display text carries exactly the lexical content of its source."""
    return lexical_text(display_text) == lexical_text(source_slice)


__all__ = [
    "lexical_text",
    "is_presentation_punctuation",
    "matches_source_slice",
    "source_sentence_texts",
    "subtitle_source_slice",
]
