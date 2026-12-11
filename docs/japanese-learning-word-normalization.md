# Japanese Learning Word Normalization

The `word-normalization` stage runs after homophone correction and
sentence-boundary resolution. It is enabled by default;
`--disable-word-normalization` skips it (`--enable-word-normalization` is a
deprecated no-op). Disabling it removes learning words and, unless the
homophone resolver is enabled, also the Sudachi analysis the boundary and
cleanup stages receive, which is how the pipeline behaved before this was the
default. The resolver stays optional and needs the analysis.

Making the analysis the default changes what the sentence-boundary stage gets
as input, so its stage fingerprint (and every later one) changes; only the
Whisper and WhisperX alignment stages keep their cache entries. If Sudachi or its dictionary (`sudachipy`, `sudachidict-core`, both declared
dependencies) is unavailable the run fails before any
audio is processed.

The learning-word stage fingerprints the morphology rule source itself. Changes
to that file invalidate this stage and its downstream results while leaving
earlier stage fingerprints unchanged. Candidates are lookup suggestions: a
core verb such as `願う` does not by itself represent the full meaning of an
honorific expression such as `お願いします`.

Cached results also depend on the installed Sudachi and dictionary packages.
Components that read Sudachi output expose `cache_fingerprint_identity`, which
the runner adds to their stage fingerprint (see
`infrastructure/analysis_environment.py`). User dictionaries and edited
dictionary files that keep the same package version are not detected.
The default transcriber uses Sudachi for retry decisions, so a Sudachi upgrade
also invalidates transcription and downstream caches. Sentence boundary resolution
and subtitle construction fingerprint the installed spaCy, GiNZA and Japanese
model package versions. A GiNZA upgrade therefore invalidates sentence boundary
resolution and later stages while retaining transcription and alignment caches.
Editing model files without changing the package version is not detected.

## Morphology fields

Each learning word also records:

| Field | Meaning |
| --- | --- |
| `lemma_candidates` | Heuristic lookup candidates, not verified dictionary entries. Several entries when the core is unclear, e.g. `木村先生` gives `木村先生, 木村, 先生` and `勉強して` gives `勉強する, 勉強`. |
| `reading` | Sudachi-derived **surface** katakana reading (not audio-verified) (`聞こえない` gives `キコエナイ`, not the reading of the lemma `聞こえる`); never use it to constrain dictionary lookup of a lemma. Empty if any morpheme lacks a reading or the word contains a numeral or counter (`30分` would be read `サンレイフン`), meaning "unconfirmed". |
| `part_of_speech` | POS of the head morpheme. |
| `morphemes` | Constituents with `surface`, `start_char`, `end_char` (same whitespace-stripped coordinates as the word), `part_of_speech`, `lemma`, `reading`. |

Morphology is derived after unit boundaries are decided and never changes them.
If the sentence morphemes do not tile a unit exactly (for example after local
reanalysis), the fields are left empty rather than guessed.

It converts morphology into learning-oriented units without sentence-specific
replacement rules. A connective `て/で` stays with the preceding inflected
verb (`聞いて`, `話して`), a non-independent verb and its auxiliary stay
together (`います`), and `でも` is separated from its host (`メール / でも`,
`いつ / でも`). Sudachi SplitMode C keeps compound nouns such as `学生` and
`授業` together.

Some compounds are split only because they appear after another noun. For
example, Sudachi may analyze `回答用紙` as `回答 / 用 / 紙` even though it
recognizes standalone `用紙` as one noun. The normalizer therefore reanalyzes
contiguous noun and nominal-suffix windows of two or three morphemes, longest
first. It merges a window only when standalone Sudachi analysis returns one
complete noun with the same surface. This restores `回答 / 用紙` without a
word list or sentence-specific replacement and leaves combinations that remain
multi-morpheme unchanged.

Inflectional auxiliaries remain attached to their verb or adjective, including
negative, polite, past, passive, causative, and volitional forms. Examples
include `聞こえない`, `行きました`, and `高くない`. A noun marked by
Sudachi as sahen-capable joins an inflection whose dictionary form is `する`,
so `散歩しましょう` is one unit. A following auxiliary verb still starts a
new learning unit: `話して / います`, `確認して / ください`.

These decisions use morphological metadata rather than vocabulary or sentence
replacement tables. A standalone predicate remains separate, for example
`問題 / が / ない`, and a copula after an ordinary noun remains separate,
for example `便利 / です`.

The same structural pass normalizes units that Sudachi intentionally leaves
open-ended: contiguous ASCII letter-number identifiers (`N2`), a number plus a
counter-capable noun (`2番`), and adjacent katakana nouns
(`ポイントカード`). These rules use Unicode character classes and Sudachi
part-of-speech features rather than identifier, counter, or compound word
lists. Copular auxiliaries attach only to morphologically compatible
predicates, preventing a new `では` clause from being absorbed into a preceding
verb such as `休みましょう / で / は`.

The stage writes separate `learning_words` and never replaces the sentence's
aligned `words`. A learning word records its sentence character span and the
contiguous aligned-word indexes that support it. When a source alignment token
is divided, only the learning-word time is estimated by character position and
marked as estimated. When complete aligned tokens are joined, their time ranges
are joined without changing the source tokens.

Install only this optional capability with:

```console
python3.12 -m pip install -e '.[word-normalization]'
```

### Source-gap playback projection (2026-11-22)

An experiment changed exact-boundary learning-word starts to the following
source onset. Although cue47's onset passed listening, this changed pause scores
and moved one display cut to an explicitly user-rejected location. That
normalizer change was reverted; its patch, tests and rejection evidence remain
under `output/word-onset-gap-fix-2026-11-22/`.

The replacement operates only after the builder has selected and padded its
cues. It preserves the planner's inputs, every text cut and every endpoint.
For an internal cue start still at or before the preceding source token's end,
require exact source-text correspondence, an exact source-token start at the
cut, and a positive source gap. Project into that gap using the midpoint of the
preceding learning unit's end and the following source onset. Already-in-gap,
within-token, mismatched, overlapping or too-short results remain unchanged.
It changes no syntax rules, weights or case-specific production exceptions.

Two-recording replay retained all cuts/endpoints and unchanged normalized words:
2025-07 adjusted 14 playback starts; 2025-12 adjusted 11. The rejected offset39
is absent and existing offset20 retained. Cue47's start is again 220.5055 s,
identical to the user-confirmed complete onset with no preceding speech.
Other adjusted starts have not all been listened to. The end stays 224.598 s,
a confirmed trailing-bleed issue requiring separate work. Both recordings passed
validation and JSON/SRT diagnostic export; formal outputs were not overwritten.
See `playback-only-report.json` and `playback-only-export-verification.json` in
the evidence directory. Builder helper/source identity invalidates old caches.
