# Japanese Sentence Boundary Resolution

The local Japanese sentence boundary resolver runs before subtitle building.
It uses aligned word timing, terminal punctuation, sentence-final expressions,
timing evidence and Japanese dependent continuations to preserve grammatical
sentence units.

## Boundary evaluation dataset

`data/sentence_boundaries/2021_12_n2.json` is the first punctuation-free
sentence-boundary evaluation set. It is generated from
`input/2021年12月N2听力.md` with:

```console
python3.12 -m jp_learning_platform.boundary_dataset \
  "input/2021年12月N2听力.md" \
  "data/sentence_boundaries/2021_12_n2.json"
```

Each sample stores punctuation-free `input_text`, ordered sentence spans and
the character offset after which each semantic boundary occurs. Every sentence
also records its source line, speaker and one of four roles: `instruction`,
`dialogue`, `question` or `option`. The generated annotations are marked
`silver`: terminal punctuation, speaker turns, source line breaks and explicit
exam-item structure provide the initial labels. Structurally inconsistent
items are marked `needs_review` for manual verification.

Reference boundaries carry independent dimensions: `language_sentence`,
`speaker_turn` and `content_structure`. The evaluator calculates sentence
precision, recall and F1 only from `language_sentence`. Pure role, option and
item boundaries are excluded from both language true positives and false
positives until a structure-layer hypothesis exists. Speaker-turn and content
structure dimensions remain explicit `reference_only` baselines.

## Speaker-turn evidence

The sentence-boundary stage records `speaker_turn_candidates` separately from
accepted language-sentence `decisions`. A candidate is inferred from general
Japanese conversational evidence such as an independent response, a
question-answer transition, a morpheme boundary and timing. It does not assign
or imply a `speaker_id`.

`boundary_accepted` is true only when the surrounding text also supports two
independent linguistic utterances. Filled pauses and same-speaker prefixes such
as `うん、これから...` may remain turn candidates without creating a sentence
boundary.

### Short acknowledgement followed by a restart

The 2025-07 cue 108 case 「はい｜じゃあさっきのところだけ調整してくれる」 is a speaker change confirmed by the user and reference transcript. The saved 04d input has an internal ASR edge at 534.254 s. Stage 05 records a `response_handoff` candidate but rejects it because the unpunctuated restart fails the topic-restart check. The estimated gap is 84 ms.

A scan of 32 saved 04d inputs found nine occurrences of 「はい」 followed by 「じゃあ」「では」「それじゃ」 or 「それでは」. Only the motivating case had an internal ASR edge at that position. Reference-labelled same-speaker controls include 2018-12 cue 103 「はい、じゃあ、会場も広いほうがいいですよね」 and 2021-07 cues 65–66 「はい、じゃあ、そうします」. The latter is already split in the current output. Same-speaker identity alone does not determine whether an existing display break is appropriate.

In a read-only predicate replay, accepting 「じゃあ」 as a restart recovers the motivating edge. It would also split the 2018-12 control when that speaker's actual clause is isolated and the same kind of ASR edge is injected. This is a stress test, not a naturally occurring ASR edge in that control. Offline pyannote 3.1 assigned the same local label to both sides of the known 2025-07 speaker change, so it did not corroborate the change in this window. Reports are stored under `output/jlpt-n2/boundary-audit-2026-11-15/short-response-handoff`. No automatic rule or subtitle was changed.

An offline ECAPA comparison used reference-labelled speaker windows from
each of the three conversations as anchors. The target turns were excluded
from the anchor pools. Holding out each anchor in turn reproduced its
reference label in all 20 comparisons. With the saved word boundary, the
2025-07 acknowledgement was closer to the woman's anchors and the following
request to the man's anchors. Moving the cut 100 ms later flipped the
acknowledgement to the man's anchors while leaving the request stable.
The two same-speaker controls retained their relation in all five window
variants. One 2021-07 variant was nearly tied. These are relative scores
from selected windows, without an acceptance threshold or a production
mechanism for building the reference-labelled anchor pools. See
`short-response-handoff/context-anchor-comparison.json` alongside the
prior reports.

On 2026-11-16 the same anchors were reused with independently measured
acoustic endpoints. The probe used 10 ms RMS frames, four levels from
−45 to −60 dBFS, and only a unique quiet interval of at least 60 ms with
an edge near the saved boundary. In 2025-07 the interval ran from about
533.734–533.744 s to 534.214–534.224 s. Removing it left only
154–214 ms in the left analysis window, including the added pre-roll.
ECAPA supported the confirmed change in only two of eight configurations,
with a near tie in both. The longer right side remained closest to the
man's anchors. The 2018-12 same-speaker control matched in all eight
configurations; the 2021-07 control had no qualifying interval and was
left unresolved. Energy locates a quiet interval without identifying the
speaker or proving the exact phonetic endpoints. See
`short-response-handoff/acoustic-anchor-comparison.json`.

The 2026-11-16 reference-assisted replay tested exact, unique local anchors
for the nine acknowledgement/restart candidates. One candidate matched a
labelled speaker change, five matched the same speaker, and three were
unresolved. Only the confirmed change also had an original internal ASR
edge. Injecting it in the Stage 05 replay split 2025-07 cue 108 at 「はい」.
The full JSON/SRT text agreed, and the 2018-12 and 2021-07 control outputs
matched their respective baselines. This replay retains the existing
alignment times and does not apply reference punctuation or report a
playback validation. See `short-response-handoff/reference-replay/report.json`.

Stage 05 now supports the same boundary through the opt-in
`--sentence-boundary-reference` input for a single recording. This path
requires an original internal ASR edge after a standalone 「はい」 and
consecutive reference lines labelled as two different speakers. It
checks the full right-hand text after ignoring punctuation and spacing,
and requires the local anchor to occur only once in each input. Same
speaker, missing labels and ambiguous matches add no boundary. The
reference content participates in the Stage 05 cache fingerprint.

## Unmarked request endings

Stage 05 can recover an unpunctuated request ending after the grammar-based
merge passes. The candidate must be an internal ASR edge already present in
the input, with a complete request on the left and a clause on the right.
Explicit quotative and exemplifying continuations are excluded.

The resolver uses local `ffmpeg` decoding to find at least 450 ms of low
energy below −50 dBFS in the final aligned unit's window. The interval must
end within 80 ms of the next unit's recorded onset. When GiNZA parses a
modifier across the candidate edge, both pYIN frame lengths must show a
voiced terminal rise, including a rise of at least one semitone between the
last two windows. Missing acoustic evidence leaves the grammar-based result
in place. The boundary is recorded as `acoustic_request_boundary`.

For a request asking an explicit group to go somewhere, Stage 05 can also
check for a separate schedule. The right side must introduce a topic with a
duration and stop at a suspended copula. Only the first bounded clause of
the immediately following ASR segment is consulted, and it must give a
time-specific part of that schedule. If the local pause also qualifies,
Stage 05 can accept this stronger contextual evidence even when terminal
pitch is unresolved. It records `request_before_schedule`. The next
segment's words stay in their original segment.

The ordinary Stage 05 and downstream writers were replayed from saved
pre-05 inputs for 32 N2 recordings. The schedule check adds the request in
2012-12 to the previously verified requests in 2016-07, 2022-12 and
2025-07. The 2022-12 export also keeps 「動かさないでいきましょう」
together. Coverage remains limited for natural attributive controls with
long pauses.

## Alignment-held silence

Some forced aligners represent a pause by extending the preceding word until
the next word starts. The resolver recognizes unusually long per-character
word durations as a boundary signal. It caps only the boundary word's sentence
time to a conservative speech duration; the original segment time remains
available, and the following sentence retains its original start time.

An aligned `か` is treated as a question boundary only when timing supplies
independent evidence. An abnormally extended alignment is sufficient; a
normal held pause is sufficient only when the preceding clause already ends
in a configured complete sentence-final form. This structural rule avoids
lexical exclusion lists and preserves indefinite, listing, modal, and embedded
question constructions. A confirmed boundary receives a question mark when
the aligned transcript omitted one. Both Japanese and ASCII question and
exclamation marks protect that boundary from later subtitle merging.

## Connective clauses

An adjacent clause ending in the connective forms `て` or `で` may be joined to
its following main clause when timing and linguistic evidence support it. The
current domain model has no acoustic speaker identity, so it cannot establish
that the speakers agree. A perceptible pause
is represented with `、`; tightly contiguous morphology such as `話して` plus
`います` is joined without punctuation.

## Cross-segment dependent continuations

Adjacent segments are merged when all of these conditions hold:

- the next segment begins with a configured dependent continuation such as
  `とき`, `場合`, or `ため`;
- the gap is non-negative and no greater than the configured maximum;
- the preceding sentence has no terminal punctuation;
- no configured linguistic turn-boundary veto applies.

The merge combines sentence text, aligned words, and time ranges before
subtitle construction. Remaining segment positions are reindexed from zero.
The resolver protects terminal punctuation, configured turn cues, and long
pauses. These cues do not establish actual speaker identity; a real speaker
change can still be merged when the available linguistic evidence misses it.

For example:

```text
学生は授業を休んだ
とき、どのように宿題を確認しますか?
```

becomes one sentence with the union of both time ranges:

```text
学生は授業を休んだとき、どのように宿題を確認しますか?
```


## Fixed auxiliary continuation at a question-particle candidate

When language analysis is enabled, a close `か` boundary is rejected if the
joint dependency parse identifies its following particle, verb and auxiliary
as a fixed chain attached to that boundary head. This preserves constructions
such as `かもしれない` without recording-name, timestamp or full-sentence
exceptions. It reuses the existing maximum grammar-gap setting, does not
change pause thresholds, and leaves explicit terminal punctuation authoritative.
Missing/incomplete dependency evidence does not activate the guard. A real
question followed by conditional `もし` or alternative `もしくは` is not a fixed
auxiliary chain, as covered by regression controls.

The July-2010 development fixture, other inflections and question controls run
through actual Sudachi/GiNZA; the recorded case also reaches builder, merger,
validator and JSON/SRT. No Dec-2010 observations or fixtures are used for this
change. This repairs grammatical grouping, not speaker identity or acoustic
alignment. Merging a formerly short cue can remove its minimum-duration padding;
in the recorded replay the final cue ends at the original sentence/word end
167.920 s instead of padded 168.108 s. That playback endpoint has not been
listened to, so phonetic completeness is not claimed.


### Closed-clause restart reconstruction (2026-11-25)

The v32 resolver admits a boundary without the ordinary pause threshold only
when a complete polite/final-particle clause and the following complete clause
have distinct joint-parse predicate roots. Nominal predicates require a copula;
the right clause must have an explicit case/topic-marked argument. Attached
quotes, complements and connectives remain protected. The same evidence guards
against subsequent within-segment remerging. Existing trusted ASR reasons retain
priority. No global pause threshold or dependency weight was changed.

Recorded 2025-07 greetings and negative-final-particle cases now remain separate
through normalization, building, merging, readability and validation. Whole-input
replays add four 2025-07 boundaries and one 2025-12 boundary, removing none and
preserving text. All five correspond to periods in the supplied reference texts.
An initial overbroad apology/explanation split was rejected during audit and is
covered by a negative regression. Three synthetic natural splits lacking two
joint-parse roots remain explicit strict-xfail known misses. Audio endpoints at
new boundaries have not been listened to; this is text-boundary acceptance only.

Checks: 692 passed, three known misses, one unrelated failure because the existing
`data/sentence_boundaries/2021_12_n2.json` fixture is absent. Evidence and exact
test command: `output/closed-clause-restart-fix-2026-11-22/framed-right-v2/`.
Formal JSON/SRT outputs were not overwritten.


### Lexical integrity during dependent-prefix completion (2026-11-25)

Revision v33 rejects a locally complete-looking prefix when its cut crosses a
joint compound, fixed, flat or numeric dependency, or a dependency token itself.
This prevents ASR errors from being amplified into false completed clauses.
It does not correct recognized text: the recorded 良し月/年月 case still needs
validated transcription repair and realignment, not a fixed text replacement.


### Number ownership across ASR boundaries (2026-11-25)

Revision v34 jointly confirms consecutive numbered items, including a head whose
ordinary body-opening noun is misanalysed as a suffix after the numeral. Such
ambiguity is not a global counter override: a run must contain the configured
minimum independently non-quantity anchors. Fused quantities and hosts still
analysed as counters without the numeral remain protected. Confirmed trailing
item numbers are moved with their source words to the following body.

After a confirmed sequence, an ASR-marked, strongly paused terminal number plus
番 can be separated as the next question label; ordinal 番目 and incomplete
particle prefixes remain protected. Unanchored partial sequences stay unchanged.
No text replacement, display-glyph conversion, source timing fabrication or
recording-specific production rule is added.

Whole-recording replay changes only the 2025-07 option group: three proper
boundaries added and two misplaced boundaries removed. 2025-12 is unchanged.
Numbered bodies and header survive build/merge/readability and validation.
Recognition タグ/家具 remains unresolved; new audio endpoints are not listened
to. Formal outputs were not overwritten. Evidence and tests:
`output/numbering-fix-2026-11-25/verification.json`.

### Duplicate next-question label at an option tail (2026-11-26)

Revision v35 permits one explicitly audited text deletion: an unsupported single
trailing digit duplicated by an immediately following number+番 question header.
It requires a confirmed consecutive option run beginning at 1, enough independent
anchors, an ASR edge at the tail, exactly zero alignment confidence, at most 40 ms
of aligned duration, at most 100 ms to the matching header, and a held preceding
word under the existing effective-gap test. Missing confidence is not zero.
Ordinal 番目, ordinary quantities, incomplete runs and nonunique source sentences
remain unchanged. A separate ASR option prefix fused with a numeric body opening
can be recognized only when the first morphological token demonstrably crosses
that explicit prefix boundary. No recording, phrase, subtitle index or timestamp
is part of the production condition.

The complete original sentence must occur uniquely in source text. Only that
recorded final digit is exempted from the source-preservation invariant; all
remaining characters retain the existing order check. The diagnostic reason is
`duplicate_next_question_label_tail`, retaining original left/right text.

After deletion, the existing audio tail repair can see the abnormally held final
spoken character; neither its thresholds nor display weights change. Full July
replay produces `4一人で旅をする良さ` as one cue, 1506.540–1509.583 s. The following
`2番` remains. Relative to v34, July text changes by precisely the repeated digit;
December text is unchanged. No glyph or lexical spelling normalization is added.
User listening on 2026-11-26 confirmed the candidate tail is complete. Next-sentence
bleed has not been explicitly reviewed. Formal outputs are intact.
Evidence: `output/duplicate-question-tail-fix-2026-11-26/verification.json`.

### Detached question number before a scene introduction (2026-12-01)

The detached-label recovery previously required the sentence after `番` to be
the next question itself. It therefore abstained when the sequence was a
completed prompt, an acoustically detached `番`, a scene introduction, and then
the next question. The recovery now also accepts that layout when the existing
question-label-before-scene recognizer identifies the label/scene relation and
the next sentence is a question within two seconds. The existing safeguards
remain: a zero-confidence digit of at most 40 ms, an ASR edge after that digit,
an isolated speech burst around `番`, and a preceding complete question.

This is a structural extension for labels before scene introductions; it does
not move ordinary numbers or labels based only on their text. A cached-upstream
full-recording replay of 2025-12 recomputed this resolver and later stages. It
placed the question in cue 37 and `2番` in cue 38 before the scene introduction;
the pipeline validator succeeded. Whisper and alignment were reused from the
same recording's content-addressed cache.

### Temporal topic plus ordered action question split by ASR (2026-12-01)

The 2025-12 06:34 example had the ASR fragment `男の人はこの後` followed by
`まず何をしますか` after a 1.083 s gap. Stage 05 had retained these as separate
sentences, so the subtitle builder simply emitted them separately. The generic
cross-segment scorer found no lexical or dependency evidence, applied only the
long-gap penalty, and rejected the merge. A parallel sentence at 07:42 in the
same recording already arrived as one complete ASR span.

The resolver now recognizes this structural family: a demonstrative temporal
frame ending in `後／あと`, followed by an ordering adverb (`まず`, `次に`,
`最初に` or `先に`) and a complete interrogative action clause. It adds the
existing strong structural evidence score and permits the existing 1.25 s
connective-continuation limit for that frame; the general grammar gap and score
weights remain unchanged. The resolver's cache identity now includes this
module-level merge logic, so edits to these helpers invalidate the cached stage
instead of silently replaying an older 05 result.

A full 2025-12 pipeline replay reused Whisper and alignment from the
content-addressed cache, recomputed stage 05 onward, and completed in 354.85 s.
The final output has `男の人はこの後まず何をしますか？` as one cue (cue 82),
keeps the preceding scene introduction separate, and passes the pipeline
validator. The same run places the earlier detached `2番` in its own cue before
the next scene introduction. This confirms the motivating recording; a broader
independent regression set is still needed before claiming general error rates.

### Complete response at the start of an over-limit subtitle (2026-12-01)

In the 2025-12 recording, the subtitle builder had to divide the 43-character
sentence `そうですねスムーズにご案内できるように空いた席のお皿はできるだけ早く下げるようにします`.
Both the boundary after the complete response `そうですね` and the later
boundary after `スムーズに` were safe. The global short-piece cost preferred
the later cut, leaving the response fused to the next clause.

The display planner now recognizes a bounded family of complete response
utterances only when they begin the sentence and the exact boundary is already
safe. When the planner must divide a sentence, that response boundary does not
incur the short-character-fragment penalty; the duration penalty and all other
planner costs remain. This does not force a cut when the sentence fits as one
cue. A standalone response cue receives display punctuation `。`; source text
and character ranges remain unchanged, and normalization validates the cue
against its source range while permitting presentation punctuation.

A cached-upstream full-pipeline replay of 2025-12 changed only the two cues for
this sentence: cue 43 is now `そうですね。` (189.481–190.504), and cue 44 is
`スムーズにご案内できるように空いた席のお皿はできるだけ早く下げるようにします`
(190.504–195.824). The other 423 subtitle records match the prior build, and
the pipeline validator succeeded. This verifies the motivating case, not the
precision or error rate of the response family on unseen recordings; other
member expressions still need ordinary class-level regressions.

The same rule has a pause-and-prosody path for an exact leading response
followed by a discourse launcher (`えっと`, `ええと`, `あの` or `それでは`).
That boundary must already be safe. It is retained as a high-priority planner
candidate only when the source audio also has the existing detector's sustained
quiet interval (at least 450 ms at -50 dBFS, ending within 80 ms of the next
onset) and a terminal pitch rise of at least one semitone. The candidate may
still lose to the whole-sentence path or another cut; it is not forced.

The 2025-12 case `そうだねえっと今調理が追いついていないからキッチンの手伝いを優先してくれる`
has a detected quiet interval starting at 196.901 s, 463 ms before `えっと`,
and the terminal-rise detector passed. Cue 45 is now `そうだね。`
(196.340–197.364); cue 46 begins `えっと今調理が追いついていないから...`
(197.364–202.384 after the existing tail stage). The full pipeline validator
succeeded. Compared with the immediately prior build, this added one cue and
changed no other stage-07 sentence. This is one real-audio confirmation of the
candidate path, not validation of the listed launchers as a whole. In
particular, the acoustic thresholds are reused from an existing request-boundary
detector and have not been calibrated on a separate response/filler set.

### General phonetic tail experiment (2026-11-26)

`experiments/replay_subtitle_tail_boundaries.py` provides a read-only prepare/run/
compare entry point. It accepts any subtitle document, optionally selecting
pairs for a fixed regression set. It has no recording, phrase or timestamp
exceptions. Complete sentence tails are tokenized with the project analyzer;
partial sentence tails are not silently mapped to another word.

The candidate hypothesis uses two complete-pair windows (350/700 ms outer
margins), exact word-label mapping, finite ordered phone intervals, agreement of
both edges within two 10 ms frames, and a final spoken phone endpoint before the
following onset. The later final-phone endpoint is retained. Existing quiet
endpoints are preserved; candidate endpoints must be quiet at all frozen levels
(-45/-50/-55 dBFS). Both shortening and extension use the same assessment.
These constants are an experiment specification, not an accepted production
rule. Window agreement and energy do not establish speech ownership. Every
candidate remains pending listening and validation on unseen recordings.

The nine confirmed defects and two clean controls were prepared together under
`output/playback-nine-audit-2026-11-26/two-window-phonetic-v1/`. Twenty synthetic
assessment/mapping tests pass. Real MFA execution is blocked: the configured
`/tmp/jp-mfa-isolated` environment lacks its mfa executable, model archives and
full dictionary, and its Python cannot load its standard library. Extracted
model fragments are not substituted for the registered models. No production
stage or formal subtitle time has been changed by this experiment.

### Opt-in phonetic subtitle tail extension

`transcribe --phonetic-subtitle-tail` runs after existing automatic onset and
tail processing, before reviewed timing and validation. It requires local
MFA and the three Japanese models. It only considers complete source-sentence
tails with a saved gap of 0.10 to less than 1.75 seconds. Two windows must agree
on both phonetic edges within 20 ms. The later end must extend the cue by over
20 ms, precede both the mapped next onset and saved next cue start, and have
a quiet endpoint. Reviewed cues and overlaps are excluded. The flag defaults
to off. The phonetic stage never shortens cues.

### Opt-in shared playback boundary repair

`transcribe --phonetic-shared-boundary` checks touching cues from separate
sentences with local MFA. Both windows must agree on the previous tail and
next onset within approximately 20 ms, and the saved boundary must trail
both estimated next onsets by at least 100 ms. The midpoint of the common
phonetic gap must pass the local quiet check. The stage moves both cue edges
together, respects reviewed timing protection, and checks for overlapping
third cues. It runs after optional phonetic tail extension and before
reviewed timing and validation. The option defaults to off.

### Opt-in acoustic evidence for long cross-ASR handoffs

`transcribe --acoustic-merge-veto` uses local pyannote 3.1 and SpeechBrain
ECAPA models to review recorded merges whose original ASR boundary remains
inside a resolved sentence. Candidate selection is independent of the wording
and the merge reason. It checks an original alignment gap of at least 200 ms
and two source sentences lasting 1–20 seconds each. The two context margins are 24 and
32 seconds. Both runs must identify different speakers with a top similarity
of at least 0.25 and a lead of at least 0.10 on each side. Each target is excluded
from the acoustic references. Only an original word edge matching a recorded
merge can be restored. A cut is deferred if a resulting sentence part would
be shorter than one second. Model files and software versions enter the cache key.
The option defaults to off and does not require a reference transcript.
Playback time corrections use separate options.
