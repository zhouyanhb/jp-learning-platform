# Holdout validation protocol for subtitle boundaries

Status: draft. Fix the "Frozen before listening" section for a chosen material, in the repository, before that material is run or listened to.

## Purpose

Estimate, on material that did not shape the rules, what a boundary change did, and also what it left alone. Replays of changed boundaries find mistaken splits; they cannot find cross-speaker merges that a rule never touched. Both are needed.

## What counts as holdout

Material is a holdout only if all hold:

- It was not used to write, tune or select any speaker-turn, boundary, homophone or timing rule.
- Nobody listened to its boundaries, saw its replay differences or used it as a diagnostic or regression case before the protocol was fixed.
- It is chosen by a rule written down first, not by browsing outputs.

The following are development samples and are never holdouts: the four N2 recordings in the 2026-11 overall replay (2021-12, 2024-12, 2025-07, 2025-12), the drama episodes used there, the 18 diagnostic cases, and the seven listened boundary groups. A holdout is only independent for the evaluation fixed in advance. Reporting that evaluation once keeps its value. Once it is used to adjust a rule, choose between options or tune a threshold, it is no longer an independent check of that change, and the next check needs new material.

## Frozen before listening

Record in the repository, before running anything on the material:

1. Recording identity (file name and SHA-256) and the exact continuous time range, with the selection rule used (for example "next recording not listed above, first contiguous 15 minutes after the exam instructions").
2. Code identity for both the baseline and the version under test: the commit hash and, when the working tree is not clean, a reproducible snapshot (an archive or a patch against that commit) together with its SHA-256. Include any untracked or ignored code and configuration used by the run; a patch alone may omit those files. A commit hash plus "working tree not clean" cannot reproduce the code that actually ran. A comparison across several modules cannot attribute an effect to one rule; say which modules differ.
3. Stage inputs and run configuration, including whether the dependency homophone check was on.
4. The speaker-turn reference for the range and how it is obtained: a fixed parsing method for the reference text, or listened turns, with the unaligned and unlabelled parts recorded as such. Reference-derived strata are only valid when this method is fixed first.
5. How positions are sampled, with a recorded seed when sampling is used (see "What is checked").
6. The review fields and allowed values below.
7. What will be reported and what will not be claimed.

## What is checked

- All changed boundaries, merged to events by recording, offset and direction. Added and removed are separate events. Nearby opposite changes are clues, not proof of a moved cut.
- The sampled unchanged boundaries.
- Speaker turns, not only boundaries. Walk the turns of the chosen range (from the fixed reference method, or from listening) and compare them with the subtitle boundaries, including turn changes where the output has no boundary at all. A cross-speaker merge with no cut produces no boundary, so it never appears in a list of changed or unchanged boundaries; sampling only existing boundaries cannot find it.
- Sampling of existing unchanged boundaries, when the range is too large to check all: every boundary if small, otherwise a stratified sample with a recorded seed. Strata come from the fixed reference method (different-speaker candidate, same-speaker candidate, no label), never from positions found by the tool under test.

## Review fields

Recorded independently; none implies another.

| Field | Values |
|---|---|
| `speaker_relation` | `same`, `different`, `uncertain` |
| `audio_window` | `complete_clean`, `mixed`, `clipped`, `wrong_content`, `uncertain` |
| `cut_appropriateness` | `appropriate`, `too_early`, `too_late`, `inappropriate`, `uncertain` |
| `evidence` | `listened`, `reference_only`, `none` |

Rules:

- A speaker relation from an acoustic or short-clip comparison counts only when both short windows are `complete_clean`. A relation the listener heard clearly from a longer context may be recorded as `listened`, with the incomplete short windows kept as their own `audio_window` values.
- `cut_appropriateness` is judged on meaning and playback of the real cue, not on the reference or on a model. Splitting a same speaker is not an error by itself; a cut inside a clause or a clipped utterance is judged by how it plays.
- A reference line is a candidate, not an audio fact. Where it disagrees with listening, keep both.
- `uncertain` is reported as its own count and is never folded into "correct" or "wrong".

## Listening material

For each event: a long context clip, the left and right pieces on both sides of each relevant cut, and, when a cut moved, old and new cuts side by side. Include already known judgements so nothing is reviewed twice. Present old and new in an order that does not reveal which is the new rule when practical.

## Reporting

Report counts per field value for changed and for sampled unchanged boundaries separately, with the size of each stratum and the sampling seed. Report turn changes confirmed by reference or listening where the output has no boundary as their own count, next to the number of turn changes that could not be judged; do not leave them out because they appear in neither boundary list. Do not report one accuracy figure, precision or recall, and do not extrapolate from the sample to other recordings. Say which events remain `uncertain` and why.

## Scope in time

The rule of fixing choices before listening applies to material chosen after this protocol is adopted. Material already listened to stays a development sample and cannot be rewritten as a pre-registered blind test.

## Not allowed afterwards

Do not change a rule or threshold to fit the holdout and then call the same material a validation of the new rule. A change made after seeing the holdout needs fresh material.

## Historical inventory addendum (2026-11-08)

2013-07 was explicitly reported by the user as inspected for 31 merges and used
for four suspended-topic comparisons; it is development-exposed material.
2010-07, 2018-07 and 2023-12 also became development material after the original
protocol list. These additions do not rewrite them as blind evaluations.

The full history inventory found matching old outputs for all 32 current N2
inputs. An old output alone does not establish that somebody inspected it or
tuned rules with it. An earlier blanket exclusion based on old outputs alone was withdrawn: batch
transcription is not development exposure. Select according to concrete
content/diagnostic/listening usage, preserving uncertainty about unseen history. See docs/holdout-selection-2026-11-07.md and
output/recording-history-audit-2026-11-08/ for the per-recording evidence. Audit
reports and inventories must not be mistaken for earlier development usage in
subsequent trace searches.
