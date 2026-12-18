# Round 15: Competitive CTC Hypothesis Analysis

## Purpose

Determine which side (left/right) of each duplicate pair has real acoustic
evidence for the overlapping target text, using CTC forced alignment with
the wav2vec2-large-xlsr-53-japanese model.

## Method

For each sample's 4 fixed duplicate pairs, we:
1. Extracted audio windows for left side, right side, and combined range
2. Ran CTC full-text backtracking with competing hypotheses
3. Compared total_log_prob and mean_log_prob_per_frame

Score interpretation:
- `mean_log_prob_per_frame`: higher (less negative) = stronger acoustic match
- `total_log_prob`: cumulative log-prob across all aligned frames
- 0 frames means CTC found no valid alignment (audio too short or no evidence)

## Results by Sample

### Sample 101: "2" duplicate (2016年07月N2听力)

| Hypothesis | Audio | mean_lp | frames |
|------------|-------|---------|--------|
| left "2" | 21ms (0.021s) | N/A | 0 |
| right "2" | 2.780s | N/A | 0 |
| right full "2店のインテリアを変える" | 2.780s | -26.89 | 80 |
| combined "2店のインテリアを変える" | 2.865s | -27.43 | 80 |

**Analysis**: The left side is a 21ms ghost segment with essentially zero
audio content (1 emission frame, all blank). The right side's full text
aligns well (80 frames, mean_lp=-26.89), confirming real speech exists
at the right's time range. The single digit "2" alone fails to align on
either side because the audio is dominated by the following words.

**Classification**: **Type 2 variant** — Right side has the real pronunciation.
Left "2" is a ghost text fragment with no acoustic evidence.

### Sample 102: "1" duplicate (2019年12月N2听力)

| Hypothesis | Audio | mean_lp | frames |
|------------|-------|---------|--------|
| left "1" | 21ms (0.021s) | N/A | 0 |
| right "1" | 3.499s | N/A | 0 |
| combined "1留学の後もずっとすごいね" | 3.688s | -27.06 | 116 |

**Analysis**: Identical pattern to sample 101. Left is a 21ms ghost segment.
Right's full text aligns well (116 frames). Single digit fails on both sides.

**Classification**: **Type 2 variant** — Right side has the real pronunciation.
Left "1" is a ghost text fragment.

### Sample 103: "ありがとうございます" duplicate (2016年07月N2听力)

| Hypothesis | Audio | mean_lp | frames |
|------------|-------|---------|--------|
| left full "ありがとうございます" | 0.360s | -16.59 | 16 |
| left "ございます" only | 0.360s | -16.66 | 13 |
| right "ございます" | 12.020s | -27.87 | 16 |
| right start "ございます" | 1.000s | -28.46 | 15 |
| right start "早速やってみます" | 1.000s | -29.60 | 16 |

**Analysis**: Left side aligns very well (mean_lp=-16.59, 16 frames in 0.36s).
Right side "ございます" is dramatically worse (-27.87). The competitive test
on the first 1s of right audio shows "ございます" (-28.46) is barely better
than "早速やってみます" (-29.60) — both are poor, confirming the right side
does NOT contain "ございます" pronunciation. This is the human-verified
Type 2 case.

**Classification**: **Type 2 (confirmed)** — Left has complete real pronunciation
of "ありがとうございます". Right side's duplicate "ございます" has zero
corresponding target pronunciation.

### Sample 104: "そうだね" duplicate (2010年12月N2听力)

| Hypothesis | Audio | mean_lp | frames |
|------------|-------|---------|--------|
| left full "ちょっと人が多そうだね" | 1.557s | -16.28 | 74 |
| left "そうだね" only | 1.557s | -13.06 | 6 |
| right "そうだね" | 0.651s | -16.82 | 20 |
| combined "そうだね" | 2.716s | -17.71 | 12 |
| combined full left | 2.716s | -17.23 | 76 |

**Analysis**: This is more nuanced. The left audio (1.557s) contains the full
sentence "ちょっと人が多そうだね" with good alignment (mean_lp=-16.28, 74 frames).
Extracting just "そうだね" from the left gets excellent per-frame score
(mean_lp=-13.06) but only 6 frames — it's a small portion of the utterance.

The right audio (0.651s) aligns "そうだね" with mean_lp=-16.82 across 20 frames.
This is weaker per-frame but covers more of the audio duration (20/32 = 62.5%
of emission frames vs left's 6/77 = 7.8%).

The combined audio shows both hypotheses score similarly (-17.71 vs -17.23),
suggesting the combined window contains both time ranges' content.

**Interpretation**: Both sides may have real "そうだね" pronunciation, but
the left side has it as part of a longer utterance (higher per-frame quality
for the "そうだね" substring). The right side's "そうだね" is a separate
short utterance with somewhat lower confidence. This is ambiguous between
Type 1 (both real) and Type 2 (right is duplicate).

**Classification**: **Ambiguous — possibly Type 1 variant**. Both sides show
some acoustic evidence for "そうだね", but the left has it embedded in a
longer sentence while the right is a standalone fragment. The right side's
weaker per-frame score (-16.82 vs -13.06) suggests it may be a lower-confidence
duplicate rather than a second real pronunciation. Human listening needed
to disambiguate.

## Summary Classification

| Sample | Left Text | Right Text | Type | Evidence |
|--------|-----------|------------|------|----------|
| 101 | "2" | "2 店のインテリアを変える" | Type 2 variant | Left is 21ms ghost; right has real speech |
| 102 | "1" | "1 留学の後もずっと?すごいね" | Type 2 variant | Left is 21ms ghost; right has real speech |
| 103 | "ありがとうございます" | "ございます早速やってみます..." | Type 2 (confirmed) | Human-verified; CTC confirms left >> right |
| 104 | "ちょっと人が多そうだね" | "そうだね" | Ambiguous/Type 1? | Both sides have some evidence; needs human check |

## Key Findings

1. **21ms ghost segments**: Samples 101 and 102 have left-side segments of
   exactly 21ms (336 samples at 16kHz). These produce only 1 emission frame
   and cannot contain real speech. This is a systematic artifact, not random.

2. **Single-digit CTC failure**: Digits "1" and "2" fail to align individually
   even when the audio contains them, because the surrounding speech dominates
   the CTC path. Full-text alignment works fine.

3. **CTC validates human annotation**: Sample 103's CTC results strongly confirm
   the human listening result — left "ありがとうございます" (mean_lp=-16.59)
   vastly outperforms right "ございます" (mean_lp=-27.87) on the same text.

4. **Sample 104 needs human verification**: Unlike 101-103, both sides of
   sample 104 show measurable acoustic evidence for the target text. This
   may represent a genuine Type 1 case (both real) or a lower-confidence
   Type 2 variant.

## Next Steps

1. Human listening for sample 104 to determine if right "そうだね" has real
   pronunciation or is a duplicate artifact.
2. Investigate the 21ms ghost segment pattern — is this a known ASR artifact?
   Could it be related to WhisperX's word boundary detection?
3. Consider whether the CTC score gap threshold can be automated for future
   duplicate classification.