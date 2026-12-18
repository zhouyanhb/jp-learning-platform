# Round 8: CTC contrast on two retained digits

## Scope

9 alignment runs on the two retained digits, all specified in advance:

| id | sample | window | text | char id |
|---|---|---|---|---|
| A1_1 | sample_031 | A1 | `1` | 7 |
| A1_kanji1 | sample_031 | A1 | `一` | 175 |
| A1_full1 | sample_031 | A1 | `１` | 2331 |
| A2_1 | sample_031 | A2 | `1` | 7 |
| A2_kanji1 | sample_031 | A2 | `一` | 175 |
| A2_full1 | sample_031 | A2 | `１` | 2331 |
| B1_3 | sample_038 | B1 | `3` | 9 |
| B1_kanji3 | sample_038 | B1 | `三` | 180 |
| B1_full3 | sample_038 | B1 | `３` | 2333 |

Windows: A1 = 2217.660–2218.060 (0.400 s), A2 = 2217.660–2219.060 (1.400 s),
B1 = 2330.950–2331.210 (0.260 s).

Method: `whisperx.align(..., return_char_alignments=True)` plus a direct
`backtrack(get_trellis(emission, [target_id], blank_id), emission, [target_id],
blank_id)`. `tokens` holds only the target character; `blank_id=0` is passed as
a separate argument and is never appended to `tokens`. Model loaded once
(`jonatasgrosman/wav2vec2-large-xlsr-53-japanese`, CPU); one ffmpeg decode of
the source; per-window waveform reused across all three text variants, so the
only thing that varies within a window is the text.

No ASR re-run, no full scan, no new samples, no 028, no production/threshold
changes, no dependencies installed.

## Results

All scores are per-frame target-token probability (see "score semantics" below).

| run | frames | backtrack frames | mean prob | mean log-prob | peak frame | peak abs time |
|---|---|---|---|---|---|---|
| A1_1 | 19 | 1 | 0.00000007 | −18.96 | 9 | 2217.849 |
| A1_kanji1 | 19 | 1 | 0.00000100 | −15.43 | 9 | 2217.849 |
| A1_full1 | 19 | 1 | 0.00000100 | −19.95 | 9 | 2217.849 |
| A2_1 | 69 | 1 | 0.005146 | −19.37 | 9 | 2217.843 |
| A2_kanji1 | 69 | 1 | 0.382762 | −13.64 | 9 | 2217.843 |
| A2_full1 | 69 | 1 | 0.001078 | −24.47 | 9 | 2217.843 |
| B1_3 | 12 | 1 | 0.000005 | −20.52 | 2 | 2330.993 |
| B1_kanji3 | 12 | 1 | 0.000260 | −19.85 | 2 | 2330.993 |
| B1_full3 | 12 | 1 | 0.000060 | −20.01 | 2 | 2330.993 |

Frame rate ≈ 20.3–21.7 ms/frame, consistent with Round 4's 21 ms.

## Finding 1: alignment position is invariant to the text

Within each window, all three text variants align to the **same single frame**:
A1 → frame 9 for all three, A2 → frame 9 for all three, B1 → frame 2 for all
three. The WhisperX word and char start/end are likewise identical across the
three variants within a window.

This is structural, not evidence about the audio. With a one-token trellis,
`backtrack` is forced to emit exactly one path through that token, so the
returned frame is driven by the emission matrix and the window geometry, not by
any confirmation that the character is present. Position cannot be used to
discriminate between `1`, `一`, and `１`.

## Finding 2: only the score changes, and it is a single-frame value

Every run's alignment spans exactly **one frame** (~21 ms). Because `merge_repeats`
averages over the token's frames, a one-frame token means the reported score is
just that frame's value — there is no span to average.

Consequence: the "high score" in A2_kanji1 (0.383) is a reading of one 21 ms
frame. It is not evidence of a complete pronunciation, and it is directly the
case the task asked about: a high score corresponding to a single frame.

Score spread is large within a window (A2: 355× between `一` and `１`), so the
text choice does move the score a lot even though it cannot move the position.

## Finding 3: widening the window did not fix sample_031's alignment

Round 7 listening found `original.wav` (the A1-sized window) contained only part
of the digit, with more of it in `after.wav`. Widening to A2 (1.400 s, 69
frames) did not move the alignment at all: still frame 9, still one frame wide,
now 2217.843 instead of 2217.849. The extra 1.000 s of audio added 50 frames,
none of which the alignment chose.

A2 does raise the absolute scores (0.383 vs 0.000001 for `一`), but that is a
different quantity from the window becoming correctly placed — and per the task
constraint, **A2 is not to be treated as an accurate pronunciation boundary**;
it may contain other speech. So widening is not shown to improve alignment, and
no precise boundary is established for sample_031.

## Finding 4: sample_038 — kanji vs ASCII

Within B1, `三` scores highest (0.000260), then `３` (0.000060), then `3`
(0.000005). All three are effectively zero in absolute terms and all three sit
on the same single frame.

**The kanji/ASCII score difference is not interpretable as "which one is
present".** Two reasons: the magnitudes are all at noise level (≤2.6e-4), and
the position is fixed regardless of text. What this shows is that the scorer
ranks `三` above `3`, nothing more.

## Score semantics (correction, important)

`whisperx.alignment.backtrack` stores `prob = emission[t-1, token].exp().item()`.
**`Point.score` is therefore a probability in [0, 1], not a log-probability.**

An earlier draft of this harness treated it as a log-probability and applied
`exp()` again, which produced values above 1.0 (e.g. 1.466). That was a bug in
the harness, not a property of the model; it is fixed, and
`all_probabilities_within_0_1` is now recorded as `true` for all 9 runs.

Separately, `whisperx.align` does `score = round(char_seg.score, 3)`. Values
below ~5e-4 therefore collapse to `0.0` in the normal WhisperX output, which is
why most B1 and A1 scores print as `0.0`. The unrounded values are kept in
`ctc_backtrack_unrounded` so the contrast is not lost to rounding. Any threshold
built on the 3-dp output would read these as identical.

## Validation

`agreement_check` in the JSON compares the direct CTC call against what
`whisperx.align` produced from the same emission. All 9 runs pass:

- backtrack start frame matches the WhisperX word start within one frame
- direct mean probability rounds to the same 3-dp value WhisperX reports
- char alignment start/end equals the word alignment start/end

This confirms the harness reproduces WhisperX. It says nothing about whether
either character is actually present in the audio.

## Conclusion and limits

- 9 runs completed with real `whisperx.align` calls and `return_char_alignments=True`.
- Alignment position is fixed by the window and emission; text cannot move it.
- All alignments are one frame wide, so no run establishes a pronunciation span.
- Window widening did not improve sample_031's placement; A2 is not a valid boundary.
- The `三` > `３` > `3` ordering in B1 is not evidence of which form is spoken.

No threshold is proposed. No production code, historical artefact, or annotation
was modified. The open question from Round 7 — where sample_031's digit actually
begins and ends — is **not** answered by this experiment, and CTC alignment as
used here cannot answer it.

## Files

- `run_ctc_contrast.py` — harness (this directory)
- `ctc_contrast.json` — all 9 runs, including per-frame probabilities, unrounded
  scores, peak frames/times, and the agreement checks