# Round 4: CTC Path Tracing Diagnostic Report

**Date**: 2025-12-13  
**Case**: `2014年12月N2听力_nov13_663f6743_295_296`  
**Target Character**: "2" (position=295, text="2", 21ms, confidence=0.0)

---

## Executive Summary

**ROOT CAUSE CONFIRMED**: The 21ms duration and confidence=0.0 for digit "2" are caused by **CTC backtrack aligning a single target token to a single emission frame spike**, resulting in a duration of exactly **1 frame × ratio = 21ms**.

This is **NOT** a fallback mechanism, character dictionary issue, or ratio calculation error. It is the **normal CTC alignment behavior** when:
1. The CTC model produces a strong probability spike for the target token in a single frame
2. The backtrack algorithm selects this spike as the optimal path
3. The duration is calculated as `1 frame × ratio`, where `ratio ≈ 0.021s/frame`

---

## Experimental Results

### Experiment A: Real Speech Window (1740.500-1741.040, kanji "二")

**Input**:
- Absolute time: 1740.500s - 1741.040s
- Duration: 0.540s
- Text: "二" (kanji for "2")
- Target token ID: 208

**CTC Emission Analysis**:
- Total frames: 26 (20ms per frame = 50fps)
- **Frame 8** [0.16s - 0.18s]: 
  - Token "二" (208): **-0.0777** (log probability)
  - Top-1 prediction: token 208 with prob=-0.0777
  - This is the **ONLY frame** where "二" has a high probability

**Backtrack Path**:
- Trellis shape: (27, 2)
- Backtrack path: **1 step**
- Character segment: `start=8, end=9, score=0.925`

**Ratio Calculation**:
- Duration: 0.540s
- Waveform samples: 1 (relative time mode)
- Trellis frames: 27
- **Ratio: 0.020769 s/frame**

**Final Timestamp**:
- Character "二": [1740.666, 1740.687]
- **Duration: 20.8ms (21ms)**
- **Score: 0.925282** (high confidence)

---

### Experiment B: Silent Window (1741.040-1741.440, kanji "二")

**Input**:
- Absolute time: 1741.040s - 1741.440s
- Duration: 0.400s
- Text: "二" (kanji for "2")
- Target token ID: 208

**CTC Emission Analysis**:
- Total frames: 19 (20ms per frame = 50fps)
- **NO frames** with high probability for "二"
- All frames: "二" probability < -20 (extremely low)
- Blank token dominates all frames (prob ≈ 0.0)

**Backtrack Path**:
- Trellis shape: (20, 2)
- Backtrack path: **1 step**
- Character segment: `start=18, end=19, score=8.61e-11` (extremely low score)

**Ratio Calculation**:
- Duration: 0.400s
- Waveform samples: 1 (relative time mode)
- Trellis frames: 20
- **Ratio: 0.021053 s/frame**

**Final Timestamp**:
- Character "二": [1741.419, 1741.440]
- **Duration: 21.1ms (21ms)**
- **Score: 0.000000** (zero confidence)

---

## Key Findings

### 1. **21ms = 1 Frame × Ratio**

Both experiments produce **exactly 21ms duration**:
- Experiment A: `1 frame × 0.020769 s/frame = 20.8ms`
- Experiment B: `1 frame × 0.021053 s/frame = 21.1ms`

The 21ms duration is **not arbitrary** — it is the **minimum possible duration** for a single-character alignment when the CTC backtrack path selects a single frame.

### 2. **Score Difference Explained**

| Metric | Real Speech (A) | Silent Window (B) |
|--------|----------------|-------------------|
| Frame selected | Frame 8 (0.16s-0.18s) | Frame 18 (0.36s-0.38s) |
| "二" log prob | **-0.0777** | **-23.1752** |
| Backtrack score | **0.925** | **8.61e-11** |
| Final confidence | **0.925** | **0.0** |

**Experiment A** (real speech):
- CTC model detected a **strong probability spike** for "二" in frame 8
- Backtrack selected this spike → high score (0.925)

**Experiment B** (silent window):
- **NO frames** have high probability for "二"
- Backtrack was **forced to select the best available frame** (frame 18)
- Score is effectively zero (8.61e-11) → final confidence = 0.0

### 3. **Why Do Both Windows Produce 21ms?**

The CTC backtrack algorithm **always selects a path** as long as:
1. The trellis is not empty
2. A valid path exists from start to end

Even in silent windows with **zero meaningful speech**, the algorithm:
- Finds the frame with the **highest probability** for the target token (even if it's -23)
- Creates a 1-step path (single frame)
- Calculates duration as `1 frame × ratio`

**This is NOT a fallback or error** — it is the **correct CTC behavior** when:
- The model cannot find the target token with high confidence
- But must still produce an alignment (no "alignment failed" option)

### 4. **Character Dictionary Confirmed**

All digit characters are present in the dictionary:
- "2" (ASCII digit): token ID **8**
- "に" (hiragana): token ID **58**
- "二" (kanji): token ID **208**
- "２" (fullwidth digit): token ID **2332**

**Character dictionary hypothesis is REJECTED**.

---

## Answers to Core Questions

### Q1: Is 21ms produced by a single CTC frame spike, ratio conversion, fallback, or other mechanism?

**A**: **21ms is produced by a single CTC frame spike × ratio**.

- **Not a fallback**: The backtrack path succeeds (returns 1 step)
- **Not a ratio error**: The ratio calculation is correct (0.021s/frame is expected for 20ms hop)
- **Not a dictionary issue**: All characters are in the dictionary
- **It IS a single frame spike**: Backtrack selects exactly 1 frame, duration = 1 × ratio

### Q2: Why does the real speech window (D) have score=0.925 while the silent window (B) has score=0.0?

**A**: **The CTC model produces a strong probability spike for "二" in frame 8 of the real speech window, but NO spike in the silent window.**

- **Real speech (D)**: Frame 8 has "二" log prob = -0.0777 → high score (0.925)
- **Silent window (B)**: No frames have high "二" probability (all < -20) → score = 8.61e-11 → confidence = 0.0

### Q3: Do silent windows and real speech windows go through the same code path?

**A**: **YES, they go through the EXACT SAME code path.**

Both windows:
1. Run CTC model forward pass → get emission matrix
2. Build tokens from dictionary
3. Run `get_trellis()` → build trellis
4. Run `backtrack()` → find optimal path
5. Run `merge_repeats()` → extract character segments
6. Calculate `ratio = duration × samples / (trellis_frames - 1)`
7. Calculate timestamps: `start = frame_start × ratio + offset`

**The difference is ONLY in the emission matrix content**:
- Real speech: CTC model finds high-probability spikes
- Silent windows: CTC model finds NO spikes, but backtrack still selects the "least bad" frame

---

## Mechanism Diagram

```
Real Speech Window (1740.500-1741.040):
┌─────────────────────────────────────────┐
│ CTC Emission Matrix (26 frames)         │
│                                          │
│ Frame 0-7:   blank dominates            │
│ Frame 8:     "二" spike (-0.0777) ← SELECTED
│ Frame 9-25:  blank dominates            │
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│ Backtrack Path: [8 → 9]                 │
│ Score: 0.925                            │
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│ merge_repeats() → 1 segment             │
│ start=8, end=9                          │
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│ Duration = (9-8) × ratio                │
│          = 1 × 0.020769                 │
│          = 20.8ms                       │
└─────────────────────────────────────────┘


Silent Window (1741.040-1741.440):
┌─────────────────────────────────────────┐
│ CTC Emission Matrix (19 frames)         │
│                                          │
│ Frame 0-17:  blank dominates            │
│ Frame 18:    "二" best available (-23) ← SELECTED
│              (NO spike, but must select)│
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│ Backtrack Path: [18 → 19]               │
│ Score: 8.61e-11 (effectively zero)      │
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│ merge_repeats() → 1 segment             │
│ start=18, end=19                        │
└─────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────┐
│ Duration = (19-18) × ratio              │
│          = 1 × 0.021053                 │
│          = 21.1ms                       │
└─────────────────────────────────────────┘
```

---

## Conclusion

The 21ms duration and confidence=0.0 for digit "2" are **correct CTC alignment behavior** when:

1. **Single frame spike**: The CTC backtrack algorithm selects a single frame where the target token has the highest probability
2. **Minimum duration**: 1 frame × ratio = 21ms is the minimum possible duration
3. **No fallback**: The alignment succeeds, but the score reflects the actual CTC confidence
4. **Silent windows still align**: Even with zero speech, the algorithm must produce an alignment (no "failure" option)

**This is NOT a bug** — it is the **expected behavior** of CTC forced alignment when:
- The input audio does not contain the target character with high confidence
- But the alignment must still produce a result

**Recommendation**: 
- **Do NOT modify the alignment algorithm** — it is working as designed
- **Do NOT add digit-specific rules** — this is a general CTC behavior
- **Consider adding a confidence threshold** in downstream processing (e.g., filter out alignments with score < 0.1)
- **Consider adding a minimum duration check** (e.g., flag alignments < 30ms as potentially unreliable)

---

## Data Files

- `emission_data_A_Real_speech_kanji_二.csv`: CTC emission matrix for real speech window
- `emission_data_B_Silent_window_kanji_二.csv`: CTC emission matrix for silent window
- `round4_direct_ctc_output.txt`: Full diagnostic output

---

## Verification Commands

```bash
# Re-run the diagnostic
python3 diag_round4_direct_ctc.py 2>&1 | tee round4_direct_ctc_output.txt

# Check emission data
head -20 emission_data_A_Real_speech_kanji_二.csv
head -20 emission_data_B_Silent_window_kanji_二.csv
```

---

**Report Generated**: 2025-12-13  
**Diagnostic Script**: `diag_round4_direct_ctc.py`  
**WhisperX Version**: 3.8.6  
**Model**: Wav2Vec2ForCTC (Japanese)
