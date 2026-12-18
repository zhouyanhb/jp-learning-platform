# Round 6 — Fixed 6-Sample Stage Trace

Round 5 is frozen and is not used for any research conclusion. This round traces
only the 6 fixed manual-annotation samples through their real artifacts.

Run directory (fixed): `output/jlpt-n2/.work/20261113_105032_585579/`
Manifest: `experiments/boundary-candidate-extraction-20251211-v2/annotation_output_v3/samples_manifest.json`

No audio generated. No corpus statistics. No production code, historical
artifact, manual annotation, or Python environment touched. No ASR/CTC re-run.

---

## 0. Acceptance gate — PASS

Baseline `2014年12月N2听力` (sample_028), located by text+time, not by position:

| Baseline requirement | Found | Result |
|---|---|---|
| 01 position=285 | 285 | PASS |
| 01 text=`2` | `2` | PASS |
| 01 1741.040–1741.440 | 1741.04–1741.44 | PASS |
| 01 confidence=0.988409 | 0.988409161567688 | PASS |
| 02 position=295 | 295 | PASS |
| 02 text=`2` | `2` | PASS |
| 02 1741.040–1741.061 | 1741.04–1741.061 | PASS |
| 02 score=0.0 | `confidence`=0.0 | PASS |

**One naming correction to the baseline.** The artifacts expose no `score` field
anywhere — segment keys are `[position, sentences, text, time_range]`, word keys
are `[confidence, text, time_range]`. The value the baseline calls "02 score=0.0"
is the word's **`confidence`**. Recorded here so the discrepancy is not read as a
missing measurement later.

---

## 1. Identity verification — all 6 confirmed

All six match the task's fixed list on recording, position pair, and digit. Every
`stable_id` also embeds its own position pair, which agrees.

| sample | stable_id | recording | 04d pos | digit | verdict |
|---|---|---|---|---|---|
| 026 | `2016年07月N2听力_nov13_27b37ae6_200_201` | 2016年07月N2听力 | 200→201 | 2 | duplicate |
| 027 | `2017年12月N2听力_nov13_9a63fae3_225_226` | 2017年12月N2听力 | 225→226 | 2 | duplicate |
| 028 | `2014年12月N2听力_nov13_663f6743_295_296` | 2014年12月N2听力 | 295→296 | 2 | keep |
| 030 | `2015年12月N2听力_nov13_f1538b61_331_332` | 2015年12月N2听力 | 331→332 | 1 | duplicate |
| 031 | `2012年12月N2听力_nov13_d3e30053_333_334` | 2012年12月N2听力 | 333→334 | 1 | keep |
| 038 | `2012年12月N2听力_nov13_d3e30053_361_362` | 2012年12月N2听力 | 361→362 | 3 | keep |

No substitution was needed. Note `manual_annotation_status` is `"unknown"` for all
six in the manifest — the 重复/保留 verdicts above come from the task statement,
**not** from the manifest, and the manifest does not corroborate them.

---

## 2. Method

Positions are **never** a join key across stages. Evidence used: full transcript
text order, character offset of the digit word, time windows, and the
neighbouring words on both sides.

04d is the anchor stage (the manifest's positions are authoritative there). For
each of 01 and 02, every occurrence of the digit whose window overlaps or sits
within 1.0 s of the anchor window is collected as a candidate. Nothing is forced
to a 1:1 mapping.

---

## 3. Evidence table

### sample_028 — 2014年12月N2 — digit 2 — keep

| Stage | Pos | Seg text | Word | Start | End | Dur | Conf |
|---|---|---|---|---|---|---|---|
| 01 | **285** | `2` | `2` | 1741.040 | 1741.440 | 400 ms | 0.988409161567688 |
| 02 | **295** | `2` | `2` | 1741.040 | 1741.061 | 21 ms | 0.0 |
| 04d | **295** | `2` | `2` | 1741.040 | 1741.061 | 21 ms | 0.0 |

Positions differ per stage: 01 is **285**, 02/04d are **295**. Position 295 does not
exist in 01, so locating 01 by `position == 295` would have silently missed this
sample.

Digits occurring in recording: 01=20, 02=30. The corpus-wide digit count is large, but
only **one** candidate lies within 1.0 s of the anchor in either stage.
Neighbours: the digit is a whole segment on its own in all three stages
(`prev=None`, `next=None`), so no in-segment neighbour exists. Next segment in
02/04d is pos 296 `え、食欲なかったの?` at 1741.863.

Ambiguity: **one_to_one** in both stages. This is the gate case.

### sample_031 — 2012年12月N2 — digit 1 — keep

| Stage | Pos | Seg text | Start | End | Dur | Conf |
|---|---|---|---|---|---|---|
| 01 | **333** | `1` | 2217.660 | 2218.060 | 400 ms | 0.6900334358215332 |
| 02 | **333** | `1` | 2217.849 | 2217.871 | 22 ms | 0.0 |
| 04d | **333** | `1` | 2217.849 | 2217.871 | 22 ms | 0.0 |

Digits: 01=42, 02=58. One candidate in each stage within 1.0 s. Next segment
`今休むのは難しいよね` at 2219.324. Ambiguity: **one_to_one** / **one_to_one**.

Note this sample's 02 position is **333, not 334** — it does not shift.

### sample_038 — 2012年12月N2 — digit 3 — keep

| Stage | Pos | Seg text | Start | End | Dur | Conf |
|---|---|---|---|---|---|---|
| 01 | **361** | `3` | 2330.950 | 2331.210 | 260 ms | 0.9772056341171265 |
| 02 | **361** | `3` | 2330.993 | 2331.015 | 22 ms | 0.0 |
| 04d | **361** | `3` | 2330.993 | 2331.015 | 22 ms | 0.0 |

Digits: 01=34, 02=39. One candidate each. Next segment `ようやく雨、弱まってきたんですね。` at 2332.332. Ambiguity: **one_to_one** / **one_to_one**.

### sample_027 — 2017年12月N2 — digit 2 — duplicate

| Stage | Pos | Seg text | Start | End | Dur | Conf |
|---|---|---|---|---|---|---|
| 01 | **225** | `2` | 1465.400 | 1465.800 | 400 ms | 0.9686017036437988 |
| 02 | **225** | `2` | 1465.695 | 1465.716 | 21 ms | 0.0 |
| 02 | **226** | `2` | 1465.800 | 1465.820 | 20 ms | 0.0 |
| 04d | **225** | `2` | 1465.695 | 1465.716 | 21 ms | 0.0 |

Digits: 01=32, 02=42. **02 has two candidates**, both at `confidence=0.0`, both
21/20 ms, back-to-back. 02 pos 226 is followed by `.`.
Ambiguity: 01 one_to_one, **02 ambiguous_multi_candidate**. The 02 side cannot be
resolved to a single occurrence by this task; both are retained.

Here the repeat exists only in 02 — 01 has just one occurrence in range, so 01 is
**not** evidence of a repeat for this sample. Note also both candidates sit at
`confidence=0.0`, so nothing in the artifacts ranks one above the other.

### sample_026 — 2016年07月N2 — digit 2 — duplicate

| Stage | Pos | Seg text | Start | End | Dur | Conf | Next |
|---|---|---|---|---|---|---|---|
| 01 | **200** | `2` | 1768.310 | 1768.710 | 400 ms | 0.9959690570831299 | — |
| 01 | **201** | `2` | 1768.710 | 1768.770 | 60 ms | 0.33434203267097473 | `用` |
| 02 | **200** | `2` | 1768.626 | 1768.647 | 21 ms | 0.0 | — |
| 02 | **201** | `2` | 1768.710 | 1769.874 | 1164 ms | 0.983 | `用` |
| 04d | **200** | `2` | 1768.626 | 1768.647 | 21 ms | 0.0 | — |

Digits: 01=29, 02=31. **Two candidates in both stages.** The second occurrence
has next-word `用`, matching the manifest's right_text `2 用事が終わったらまた来れば`.
Ambiguity: **ambiguous_multi_candidate** in both stages.

The partner is contiguous in 01 (anchor ends 1768.710, partner starts 1768.710) but in
02 the partner spans 1768.710–1769.874 (1164 ms), swallowing the following words. The
partner in 02 also has `confidence=0.983`, far above the anchor's 0.0 — so the anchor
is *not* the higher-confidence of the pair here.

### sample_030 — 2015年12月N2 — digit 1 — duplicate

| Stage | Pos | Seg text | Start | End | Dur | Conf | Next |
|---|---|---|---|---|---|---|---|
| 01 | **331** | `1` | 1909.040 | 1909.440 | 400 ms | 0.8703811168670654 | — |
| 01 | **332** | `1` | 1909.440 | 1909.520 | 80 ms | 0.1417534202337265 | `ヨ` |
| 02 | **331** | `1` | 1909.229 | 1909.251 | 22 ms | 0.0 | — |
| 02 | **332** | `1` | 1909.440 | 1910.621 | 1181 ms | 0.983 | `ヨ` |
| 04d | **331** | `1` | 1909.229 | 1909.251 | 22 ms | 0.0 | — |

Digits: 01=42, 02=59. **Two candidates in both stages**; second has next-word `ヨ`,
matching manifest right_text `1 ヨーグルトの味の評判 2 ヨーグルトの蓋の改良`.
Ambiguity: **ambiguous_multi_candidate** in both stages.

Same asymmetry as sample_026: 01 partner is 80 ms, 02 partner spans
1909.440–1910.621 (1181 ms) at `confidence=0.983` vs the anchor's 0.0.

---

## 4. Structural findings

**01 and 02 disagree on segment count and numbering.** For 2014年12月N2: 01 has
444 segments / 6,231 words, 02 has 454 segments / 8,187 words. Stage 02
re-segments, which is why 01 pos 285 and 02 pos 295 denote the same digit. Any
cross-stage join on `position` is invalid; sample_028 demonstrates this directly
(285 vs 295).

**02 and 04d share position numbering and timings.** Verified across all five
recordings: identical position sequences and (except for 1 segment in
2016年07月) identical `time_range` values. They differ only in text — for
2014年12月N2, 2 of 454 segments differ (e.g. pos 375 `…続いていて` vs `…続いて`,
pos 437 `持ってっても` vs `持って`). So 04d is a **downstream text edit** of 02,
not an independent alignment. Treating 02 and 04d as two independent
measurements of the same alignment would double-count.

**02's window is always exactly the 04d anchor window** (all 6, bit-identical),
and 01's window always **contains** it. 01 spans 260–400 ms against 02's 21–22 ms.

**04d removes duplicated lead-ins that 02 still has.** Comparing 02 and 04d text
across all five recordings finds only a handful of differing segments, and they are
systematic — 04d drops a repeated lead-in:

| Recording | Pos | 02 text | 04d text |
|---|---|---|---|
| 2015年12月N2 | 130 | `問題2 問題2ではまず質問を聞いてください` | `問題2ではまず質問を聞いてください` |
| 2015年12月N2 | 367 | `問題4 問題4では問題用紙に何も印刷されていません` | `問題4では問題用紙に何も印刷されていません` |
| 2017年12月N2 | 291 | `問題4 問題4では問題用紙に何も印刷されていません` | `問題4では問題用紙に何も印刷されていません` |
| 2012年12月N2 | 199 | `問題3 問題3では問題用紙に何も印刷されていません` | `問題3では問題用紙に何も印刷されていません` |
| 2012年12月N2 | 375 | `問題5 問題5では長めの話を聞きます` | `問題5では長めの話を聞きます` |

This is why 02 and 04d **character offsets differ** even though their timings are
identical (sample_026: 5845 vs 5837; sample_030: 6251 vs 6244). For the 重复
samples this matters directly: 04d is where the repeat is collapsed, so offset or
count comparisons must not be made across the 02/04d boundary as if both were raw.

**The 保留/重复 labels are corroborated by the data, but not by the manifest.** The
three samples labelled 保留 (028, 031, 038) have **zero** additional occurrences of
their digit within 1.0 s of the anchor. The three labelled 重复 (026, 027, 030) each
have at least one. The labels are therefore consistent with the artifacts, though
the manifest itself still says `unknown`.

**Repeat partners are contiguous but not always aligned.** Where a partner exists it
begins exactly where the anchor ends in 01 (e.g. sample_026 anchor ends 1768.710,
partner starts 1768.710). In 02 the partner is often much longer than the anchor —
sample_026 pos201 spans 1768.710–1769.874 (1164 ms) and sample_030 pos332 spans
1909.440–1910.621 (1181 ms) — because in 02 these segments swallow the following
words. So the 21 ms anchor and its long partner are **not** symmetric measurements.

**Confidence collapses in 02.** Every anchor word is `confidence=0.0` in 02 and
04d, against 0.33–0.996 in 01. In the duplicate cases the *second* occurrence
keeps a high score (0.983) in 02 while the anchor occurrence sits at 0.0.

---

## 5. Limits of this round

- The manifest records `manual_annotation_status: "unknown"` for all six. The
  重复/保留 verdicts are quoted from the task statement and are **not** corroborated
  by any field in the manifest. They happen to agree with the occurrence data
  (§4), but agreement is not provenance.
- Three of six samples (026, 027, 030) are genuinely ambiguous under the stated
  evidence and are left unresolved. This is expected for repeated digits and is
  **not** forced to 1:1.
- `score` does not exist in these artifacts; see §0.
- No listening was performed, so nothing here establishes which stage matches the
  true pronunciation. In particular 01's 260–400 ms window versus 02's 21–22 ms
  cannot be adjudicated from the artifacts alone — the round-4 manual finding
  (real "2" spans 1740.500–1741.040, with 1741.040–1741.440 being silence) actually
  implies 01's window is misaligned for sample_028, but resolving that needs audio
  and is out of scope here.
- Only the fixed 6 samples were traced. No corpus-wide statistics were computed, so
  nothing generalises beyond these six.