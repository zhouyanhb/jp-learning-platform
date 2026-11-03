# Listening JSON Schema

`ListeningJsonWriter` writes the structured intensive-listening artifact.
The current version is **1.8** (`LISTENING_JSON_SCHEMA_VERSION`).

## 1.8 changes: learning words on cues

Learning words keep their existing whitespace-stripped `start_char` / `end_char`
for compatibility, and export `source_start_char` / `source_end_char` as raw
sentence-text code-point offsets. Each cue exports:

- `learning_word_indexes`: every sentence-local learning-word index overlapping
  the cue, including structure and symbol units.
- `partial_learning_word_indexes`: those whose raw span crosses a cue edge.
  A split word has the same index on both cues.
- `clickable_learning_word_indexes`: overlapping lexical units containing a
  Unicode letter, combining mark or number, excluding `is_structure` units.
  Particles and ordinary numbers are clickable; standalone punctuation and
  symbols are not. Missing morphology does not hide a lexical unit; the client
  can display an unavailable lookup result.

The source span and indexes are derived at export; an absent source range or
sentence yields no mapping. Strict pipeline validation requires source ranges;
legacy exports can still lack them. These mappings do not include dictionary
entries or JLPT levels.

## 1.7 changes: morphology

Each learning word exports `lemma_candidates`, `reading`, `part_of_speech`, and
`morphemes`. `reading` is a surface reading, not a lemma reading. Numeral and
counter units or incomplete readings use an empty string for unconfirmed.
Morpheme offsets use the word's whitespace-stripped sentence coordinates.
Candidates are heuristic lookup possibilities, not dictionary-verified lemmas.

## 1.6 changes

Version 1.6 makes the link between a linguistic sentence and its display cues
explicit. Earlier versions wrote only `index`, `text` and the time range for a
cue, so a client could not tell which sentence a cue belonged to, nor which part
of that sentence it showed, once a long sentence had been split into half
sentences.

Added, all backwards compatible (existing fields are unchanged):

| Where | Field | Meaning |
| --- | --- | --- |
| root | `char_offset_unit` | Always `"unicode_code_point"`. Unit of every `start_char` / `end_char`. |
| `segments[].sentences[]` | `index` | Document-wide sentence number, counting from 0 across all segments. |
| `subtitles[]` | `source_sentence_index` | `index` of the sentence the cue was cut from. |
| `subtitles[]` | `start_char` | Start of the cue inside that sentence's `text`, inclusive. |
| `subtitles[]` | `end_char` | End of the cue inside that sentence's `text`, exclusive. |

`source_sentence_index`, `start_char` and `end_char` may be `null` when explicitly
exporting legacy cues. The normal pipeline builds and strictly validates source
ranges before writing; the writer does not invent ranges for legacy cues.

### Sentence numbering

`sentences[].index` and `subtitles[].source_sentence_index` use one numbering.
If an input segment has no sentences, the writer materializes the same synthetic
sentence used by the builder: it contains the segment text and time range and
has a real `sentences[].index`. Every source index is therefore resolvable from
the exported sentence arrays; there are no invisible source numbers.

### Offsets

`start_char` and `end_char` are a half-open interval of Unicode code points
(Python `str` indexes) into `sentence.text` **exactly as written in the JSON**,
whitespace and punctuation included. Note this differs from
`learning_words[].start_char`, which counts characters with whitespace removed.

JavaScript strings are indexed in UTF-16 code units, which only agree with code
points for characters in the Basic Multilingual Plane. Slice with
`Array.from(sentence.text).slice(start_char, end_char).join("")`.

## Concatenation invariant

For every sentence, its cues tile the sentence text:

1. the first cue has `start_char == 0`;
2. each following cue starts where the previous one ended;
3. the last cue ends at the length of the sentence text;
4. cues appear in sentence order and every sentence has at least one cue.

So joining `text[start_char:end_char]` over a sentence's cues reproduces the
sentence text exactly: nothing lost, repeated or reordered.

`subtitles[].text` is the *display* text. Later stages normalize punctuation and
whitespace for readability (`,` to `、`, a comma after `それでは`, a closing
`？`), so it may differ from the source slice in whitespace and punctuation only.
The comparison ignores whitespace and an explicit set of presentation
punctuation, not every Unicode punctuation/control category. Decimal and digit
grouping separators, negative signs, word-internal apostrophes, hyphens, URL/domain
dots, symbols and non-whitespace format characters remain significant.
For example `3.5` cannot become `35`, `-3` cannot become `3`, and an emoji joiner
cannot disappear. The readability optimizer preserves protected separators.
This guards permitted display transformations; it is not a general proof of
semantic equivalence for every punctuation change. Clients must use the source
slice for alignment, not display `text`.

### Enforcement

`DocumentValidator` checks the invariant in the `subtitle-validator` stage and
fails the run with these codes:

| Code | Raised when |
| --- | --- |
| `missing_subtitle_source_range` | some cues carry a range and this one does not |
| `subtitle_source_out_of_bounds` | the sentence does not exist, or the range exceeds its text |
| `subtitle_source_text_mismatch` | display text and source slice differ beyond whitespace and punctuation |
| `subtitle_source_coverage` | a gap, overlap, early end, wrong start, wrong order, or a sentence without cues |

`DocumentValidator()` is strict by default. All missing ranges and sentences
with no cues are errors, even if the entire document lost its ranges or cues.
`DomainSubtitleValidator()` uses that strict default in the CLI pipeline.

Only an explicit `DocumentValidator(require_source_ranges=False)` may validate
legacy documents with no tracked cues. A mix of tracked and untracked cues is
still invalid in legacy mode. Old cache entries can still be deserialized, but
must be rebuilt before strict pipeline validation.

## `subtitles[]` item (1.8)

```json
{
  "type": "object",
  "required": [
    "index", "text", "start_seconds", "end_seconds", "duration_seconds",
    "source_sentence_index", "start_char", "end_char"
  ],
  "properties": {
    "index": { "type": "integer", "minimum": 1 },
    "text": { "type": "string", "minLength": 1 },
    "start_seconds": { "type": "number", "minimum": 0 },
    "end_seconds": { "type": "number", "minimum": 0 },
    "duration_seconds": { "type": "number", "minimum": 0 },
    "source_sentence_index": { "type": ["integer", "null"], "minimum": 0 },
    "start_char": { "type": ["integer", "null"], "minimum": 0 },
    "end_char": { "type": ["integer", "null"], "minimum": 1 },
    "learning_word_indexes": { "type": "array", "items": {"type": "integer", "minimum": 0} },
    "partial_learning_word_indexes": { "type": "array", "items": {"type": "integer", "minimum": 0} },
    "clickable_learning_word_indexes": { "type": "array", "items": {"type": "integer", "minimum": 0} }
  }
}
```

`start_char` and `end_char` are both integers or both `null`, and `end_char`
is greater than `start_char`.

## Example

```json
{
  "schema_version": "1.8",
  "char_offset_unit": "unicode_code_point",
  "segments": [
    {
      "position": 0,
      "sentences": [
        {
          "index": 0,
          "text": "えー今年度は採用を増やす予定ですが応募者数が多いので選考してください"
        }
      ]
    }
  ],
  "subtitles": [
    {
      "index": 1,
      "source_sentence_index": 0,
      "start_char": 0,
      "end_char": 17,
      "text": "えー今年度は採用を増やす予定ですが"
    },
    {
      "index": 2,
      "source_sentence_index": 0,
      "start_char": 17,
      "end_char": 34,
      "text": "応募者数が多いので選考してください"
    }
  ]
}
```

Other fields are omitted; these source ranges tile the shown sentence exactly.

## Caching

Cached pipeline contexts store the same three subtitle fields. Entries written
before 1.6 lack them and load with `null` ranges. The subtitle builder's
`display_revision` was bumped to `strict-source-range-plan-v7`, so cached results from
the subtitle builder onwards are recomputed while the expensive Whisper,
alignment and sentence-boundary stages keep their cache entries. The cache
namespace was deliberately left unchanged for that reason.
