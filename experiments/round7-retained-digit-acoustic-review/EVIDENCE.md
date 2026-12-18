# Round 7 — retained-digit acoustic review (sample_031, sample_038)

**Status: audio generated and RMS analysed. Awaiting human listening.**

Scope is two human-confirmed *retained* digits. 8 WAVs total. No CTC, no ASR, no
production rules, no thresholds, no HTML, no dependency changes.

## 0. Read this before the numbers

**RMS is acoustic energy. It cannot identify a digit.** A high-RMS frame may be
any speech, a breath, or a click; a low-RMS frame may be a quiet syllable. Nothing
below establishes that a stretch is the digit "1" or "3", nor that the 01 window is
right or wrong. Only listening can do that. The numbers are here to tell you *where
to listen*, not what you will hear.

Frame parameters: **20 ms window, 10 ms step** — experimental, not a threshold.

## 1. Source

| field | value |
|---|---|
| file | `input/source/2012年12月N2听力.mp3` |
| SHA256 | `74c9e9024c7eb156798bf8bc00f5b741…` (full value in `manifest.json`) |
| native format | mp3, 12 kHz, **2 channels** |
| decoded | 16 kHz **mono** float32, 46,523,136 samples (2907.696 s) |

The source is 12 kHz stereo. Output is 16 kHz mono per the task spec. Downmix is a
plain channel average (`pan=1c`) — not a level or dynamics change. Note the 12 kHz
native rate: content above 6 kHz does not exist in the source, so any judgement
about articulation detail is bounded by that.

**One decode feeds both the WAV cuts and the RMS.** They cannot drift apart.
Sample ranges were verified exact against requested times, and all 8 WAV SHA256s
plus the source SHA256 were re-checked independently after generation.

## 2. Windows

Both 01 windows confirmed against `01_whisper.json` before cutting (and both
`text` fields matched the expected digit):

| sample | digit | 01 position | 01 window |
|---|---|---|---|
| sample_031 | 1 | 333 | 2217.660 – 2218.060 (400 ms) |
| sample_038 | 3 | 361 | 2330.950 – 2331.210 (260 ms) |

Cuts are contiguous, no overlap, no gap:

| cut | range | samples | duration |
|---|---|---|---|
| context | 01 ± 2 s | 70,400 / 68,160 | 4.400 / 4.260 s |
| original | 01 window | 6,400 / 4,160 | 0.400 / 0.260 s |
| before | 1 s before 01 start | 16,000 | 1.000 s |
| after | 1 s after 01 end | 16,000 | 1.000 s |

`before` ends exactly where `original` starts; `original` ends exactly where `after`
starts. All are pcm_s16le / 16 kHz / mono, verified by ffprobe.

Region labels in the CSV are a **disjoint** partition: a 20 ms frame straddling a
boundary belongs to neither side and is labelled `straddles_boundary` (2 frames per
sample, kept, never discarded). Inside/outside *energy* aggregates instead classify
by overlap, so straddling frames count where they apply.

## 3. What the RMS shows

### sample_031 (digit 1) — the window looks misaligned

Energy inside the 01 window: mean RMS 0.0563, peak −9.37 dBFS.
Energy outside: mean RMS 0.0129, peak −7.99 dBFS.

The profile is not a clean burst inside the window:

- **2217.660–2217.720 — exactly zero.** The first 7 frames of the 400 ms window
  contain *no* energy at all.
- 2217.730–2217.820: near-silence rising to −66 dBFS.
- **2217.830–2217.920: the real burst**, peaking −9.38 dBFS at 2217.870.
- 2217.930–2217.990: drops back to −40…−53 dBFS.
- 2218.000–2218.060: small bump ~−30 dBFS (tail, or the start of the next word).
- **The loudest frame in the whole span is at 2218.090, i.e. *after* the window**,
  −7.99 dBFS, 30 ms past the 01 end.

So the loudest energy is outside, and the window's first 70 ms are digitally silent.
This is the same shape as the round-4 finding on sample_028 (real "2" at
1740.500–1741.040, with 1741.040–1741.440 silence), and it is *suggestive* of
misalignment — but energy shape is not proof, and a following louder word can
produce exactly this profile for a correctly placed window. **Listen to
`context.wav` to settle it.**

### sample_038 (digit 3) — the window looks plausible, unproven

Energy inside: mean RMS 0.1834, peak −8.66 dBFS.
Energy outside: mean RMS 0.0007, peak −24.25 dBFS.

- No zero-energy frames; onset is gradual from ~2330.840 (−98 dBFS) *before* the
  window.
- **The peak is inside the window at 2331.050, −8.66 dBFS**, 100 ms after 01 start.
- Sustained −9…−14 dBFS through 2331.190, then falls off.
- `before` is near-silent (mean −52.8 dBFS), `after` quiet (mean −24.3 dBFS).

Here the window brackets a strong sustained burst and the loudest frame is inside.
Consistent with a correct window — but the 260 ms span is long for a single digit,
and gradual pre-window onset means the burst may begin before 2330.950. Again,
energy alone proves nothing.

**Caveat on both:** the analysis span is only 01 ± 1 s. If the real pronunciation
extends further out, this analysis does not see it. `context.wav` (±2 s) is the
artifact to trust for extent; the RMS is only a locator.

## 4. Files

```
experiments/round7-retained-digit-acoustic-review/
  generate.py                          # single-decode generator (reproducible)
  manifest.json                        # SHA256s, ranges, sample points, RMS aggregates
  sample_031/{context,original,before,after}.wav + rms_frames.csv
  sample_038/{context,original,before,after}.wav + rms_frames.csv
  EVIDENCE.md
```

`rms_frames.csv` columns: `sample_id, digit, region, frame_index,
abs_start_seconds, abs_end_seconds, source_sample_start, source_sample_end, rms,
rms_dbfs`. Frame times are absolute against the full decode, not per-clip, so they
are comparable across files. `-inf` dBFS means exact digital zero.

## 5. Not done, deliberately

- No listening (that is your step).
- No CTC / ASR re-run.
- No sample_028 (explicitly out of scope), no duplicate samples.
- No corpus-wide statistics — nothing here generalises past these two samples.
- No normalisation or gain, so cross-sample loudness comparisons are only rough.