# Round 5 — Control Sample Set (A/B/C/D/E)

Scope: build a small **human-listening** sample set spanning the round-4 anomaly
mechanism (21–22 ms digit spans in stage 02), plus positive/negative controls.
No production code, environment, historical artifacts, or manual annotations were
modified. No ASR was re-run. No new production threshold was introduced. No fix
algorithm was designed.

---

## 1. Two probability quantities — do not conflate

The manifest and this report keep `log_probability` and `probability` separate.

| Quantity | Meaning | Where it appears |
|---|---|---|
| `log_probability` | natural log of the CTC posterior; **≤ 0**; more negative = less likely | `verify_ascii2_path.py` output, emission CSVs |
| `probability` | `exp(log_probability)`; in (0, 1] | derived only |
| `confidence` | **the artifact's own field**, written by the ASR pipeline | `01_whisper.json` / `02_align.json` |

`confidence` is **not** a CTC posterior over the emitted character. It is a
pipeline-computed field and is the only one of the three that is directly
comparable across the 21–22 ms population. In every stage-02 sample in group A,
`confidence == 0.0` exactly.

**Frame-interval caveat.** Emission frames are *labelled* as 20 ms apart, but the
time mapping actually uses `ratio ≈ 0.02077 s/frame` (measured, not nominal).
A 1-frame span therefore renders as **20.77 ms**, and the pipeline's 21 ms
rounding hides the difference. Every duration quoted as "21 ms" in this report is
a **nominal** value; the underlying physical span is 1 frame ≈ 20.77 ms. Do not
infer a sub-frame difference from a 21 vs 22 ms comparison.

---

## 2. What was verified about the mechanism

The round-4 anchor case, `2014年12月N2听力`, was re-derived by cross-stage match
(text + time + context, **never** by `position`):

| Stage | Start | Duration | Confidence | Kind |
|---|---|---|---|---|
| 02 | 1741.040 | **21 ms** | **0.0** | `standalone_segment` |
| 01 | 1741.040 | 400 ms | 0.988 | — |

Human confirmation (round 4): 1740.500–1741.040 is the complete pronunciation of
"2"; 1741.040–1741.440 is silence. So stage 02's 21 ms span is the *leading edge
of silence*, and the true utterance is almost entirely outside it.

### 2.1 The 21 ms is 1 frame, not a fallback

21 ms ≈ `ratio` × 1 frame. It is a genuine single-frame argmax, **not** a
duration floor or fallback path. Corollary: **a high score does not guarantee a
complete pronunciation range.** A one-frame span can be confidently aligned and
still be wrong about where the sound is.

### 2.2 ASCII "2" (token 8) CTC path — verified

Measured on the round-4 anchor's emission data:

| Window | Frames | argmax frame | token 8 logprob | token 8 prob | top1 overall? | CTC span |
|---|---|---|---|---|---|---|
| A_real_speech | 26 (≈540 ms) | 8 | −10.144 | 3.93e−05 | no | [8,9) → 3.93e−05, 20.77 ms |
| B_silent_window | 19 (≈400 ms) | 0 | −27.10 | 1.70e−12 | no | — |

Against the kanji form of the same digit ("二", token 208), on the same real-speech
window:

| Token | logprob | prob | top1 overall |
|---|---|---|---|
| 8 (`2`) | −10.144 | 3.93e−05 | **no** |
| 208 (`二`) | — | **0.925** | **yes** |

**Interpretation.** The ASCII "2" CTC path *executes* and *does* peak inside the
real pronunciation window, but its posterior there is ~4 orders of magnitude
below the kanji "二"'s, and it never wins top-1 in either window. The failure mode
is therefore **not** that the ASCII digit is unalignable — it is that its
posterior is too weak to reliably define a span, which is consistent with the
`confidence == 0.0` observed across group A. This is a *reuse* of existing
emission data; it is not a new CTC experiment.

---

## 3. Cross-stage structural finding

| | stage 01 | stage 02 |
|---|---|---|
| 21–22 ms single ASCII digits | **0** | **966** |
| Adjacent 20–23 ms digits | 0 | — |

This is an **inter-stage property change, not a stage-01 error**. Stage 01 never
emits these narrow spans; they appear only after alignment. The same character is
recorded as a long, high-confidence window in 01 (e.g. 400 ms @ 0.988) and as
21 ms @ 0.0 in 02. Neither row can be dismissed as "the wrong one" in isolation.

Of the 966 stage-02 hits, **937 have `confidence == 0.0`**.

---

## 4. Funnel

Artifact pairs were SHA256-de-duplicated: 235 loadable pairs after skipping
**3 byte-identical copies** (same content present under both
`output/jlpt-n2-selected/` and `output/jlpt-n2/`).

Corpus totals: 1,169,461 stage-01 words; 1,573,267 stage-02 words.

An **independence filter** was then applied. `2010-07-first15m` is a 15-minute
clip of the *same recording* as `2010年07月N2听力` (confirmed: identical opening
transcript). Counting them as two recordings would inflate the sample size, so
clusters sharing a segment-opening text keep one representative.

| Group | Raw population | After independence filter | Duplicates removed | Selected |
|---|---|---|---|---|
| A | 966 | 26 | 940 | 5 |
| B | 11,637 | 87 | 11,550 | 5 |
| C | 593,950 | 57 | 593,893 | 5 |
| D | 574 | 70 | 504 | 5 |
| E | 3,560 | 1,655 | 1,905 | 5 |

The independent populations are far smaller than the raw counts. **Any rate
computed from the raw population overstates the evidence by ~30–10,000×.**

| Group | Definition |
|---|---|
| A | stage-02 21–22 ms single ASCII digit, `confidence == 0.0` — the anomaly mechanism |
| B | digit with a historically **long + high-confidence** window in stage 01 — positive control |
| C | **non-digit** single char, long + high-confidence — digit-independence control |
| D | non-digit single char with a **very short** stage-01 window — short-span control |
| E | short **multi-char** word — contrasts the single-char collapse |

Selection is deterministic (sorted by recording, then start; max 5 per group).
Group E de-duplicates on word+text identity rather than segment opening, because
multi-char words recur heavily within one recording.

---

## 5. Sample set

25 samples, 11 distinct recordings, 4 distinct runs. All are `in_sentence_word`
in structure, except the round-4 anchor noted separately. Every sample carries
both a `*_context.wav` (±2 s padding) and, where matched, a `*_stage01.wav`.
WAV durations were verified against the recorded context windows (0 mismatches).

### Group A — the mechanism, reproduced

| Sample | Text | 02 start | 02 dur | 02 conf | 01 dur | 01 conf |
|---|---|---|---|---|---|---|
| A01_2010-07-first15m_2 | `2` | 47.188 | 21 ms | 0.0 | 280 ms | 0.992 |
| A02_2010年07月N2听力_2 | `2` | 47.188 | 21 ms | 0.0 | 280 ms | 0.960 |
| A03_2011年07月N2听力_4 | `4` | 176.505 | 22 ms | 0.0 | *ambiguous* | — |
| A04_2011年12月N2听力_1 | `1` | 84.063 | 21 ms | 0.0 | 420 ms | 0.975 |
| A05_2012年12月N2听力_2 | `2` | 620.477 | 21 ms | 0.0 | 420 ms | 0.972 |

Every sample shows the same shape as the round-4 anchor: a 21–22 ms span with
`confidence 0.0` in stage 02, against a 280–420 ms high-confidence window in
stage 01. The mechanism is **not specific to the anchor recording**.

**A03 is `ambiguous`, not `matched`.** It has 32 near-tie candidates in the
cross-stage match. It is retained deliberately and flagged: it must not be used
as clean evidence until resolved by listening.

### Groups B–E

B carries `1`/`2`/`4`/`一` at 360–480 ms with confidence 0.95–0.9998 (positive
control). C carries `戒`/`番`/`大`/`お`. D carries single kana at exactly 20 ms
(`く`/`り`/`れ`/`ァ`/`ー`). E carries multi-char words (`はい`/`さん`/`日本`/
`時間`/`スト`).

Note that D's kana sit at a **nominal 20 ms**, one frame below A's 21–22 ms, at
confidence 0.89–0.9999. Short span alone therefore does **not** predict the
anomaly; confidence does.

---

## 6. Corrected during this round

Three bugs produced confident-but-wrong output and were fixed:

1. **Self-matching cross-stage matcher.** The matcher was passed `[w]` as the
   stage-02 corpus instead of the full word list, so it trivially matched itself
   and reported `start_delta=0.000` / `matched` for every sample. This made A01
   claim a stage-01 digit at 47.188 where none exists. After the fix, A01
   correctly reports stage 01 = 280 ms @ 0.992, and A03 surfaced as `ambiguous`.
2. **Near-duplicate recordings counted as independent.** See §4.
3. **Source audio not resolved.** Historical artifacts point at paths that no
   longer exist (E's source moved to `input/source1/`). Resolution now searches
   known input roots. Glob could not be used here: the basename contains `⧸` and
   `]`, which are pattern syntax; it matches by listing instead.

32 stale WAVs left by the earlier buggy runs were removed. The manifest and the
audio directory now agree exactly at **49 files** (25 context + 24 stage-01;
A03 has no stage-01 audio because its match is ambiguous).

---

## 7. Known limitations

- **No manual-annotation file for group A was found.** Searches of `data/`,
  `output/`, and `.ai/` turned up none. Group A was screened instead as the
  stage-02 21–22 ms digits with `confidence == 0.0`. The intended A-group
  ground truth is therefore **not** yet represented, and this round's samples are
  not a substitute for it.
- **Nothing is labelled positive or negative yet.** Every sample has
  `requires_human_listening: true`. Two fields per row record what is unknown:
  whether the stage-01 window deviates from the true pronunciation, and whether
  the sample is a TRUE positive or negative.
- E draws from a **single recording** (a podcast), so E cannot support claims
  that generalise across recordings.
- All 25 selected samples are `in_sentence_word`. `standalone_segment` and
  `standalone_sentence` structures are **unrepresented** in the selection, even
  though the corpus distinguishes them.

---

## 8. Files

- `screen_samples.py` — screening + cross-stage matching + independence filter
- `build_samples.py` — driver: matching, audio cutting, manifest
- `manifest.jsonl` — 25 rows, per-sample provenance
- `screening_summary.json` — funnel counts
- `audio/*_context.wav`, `audio/*_stage01.wav` — 49 WAVs, SHA256 in manifest
- `../round5-ascii2-reuse/verify_ascii2_path.py` — ASCII "2" CTC path reuse