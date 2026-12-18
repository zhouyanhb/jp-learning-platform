# Round 11 Audit Completion Summary

**Date:** 2026-12-13  
**Status:** ✅ COMPLETE

---

## Deliverables

1. **stage_trace.json** (19KB) - Comprehensive stage-by-stage trace for all 5 samples
2. **REPORT.md** (15KB) - Detailed analysis report with findings and recommendations
3. **stage_trace_raw.json** (91KB) - Raw trace data (intermediate file, can be deleted)

---

## Key Findings

### Sample 026: Duplicate Digit "22" Persists to Final Output

**Root Cause:** Stage 05 (`sentence_boundary_resolution`) merges standalone digit "2" (confidence 0.0, 21ms) into the next segment via `cross_sentence_quantity_unit` rule, creating "22" prefix.

**Final Output:** Subtitle index 280, text "22 用事が終わったらまた来れば", time 1768.626-1771.76s

**Production Code:** `src/jp_learning_platform/infrastructure/japanese_sentence_boundary_resolver.py:2149`

**Critical Issue:** The merge logic does NOT check word confidence. Low-confidence artifact digits (0.0) are treated the same as real digits.

### Sample 030: Digits from Original ASR Output

**Finding:** Original Whisper output already contains "1 ヨーグルト...2 ヨーグルト..." with both digits. No duplication mechanism observed. This is NOT the same anomaly as sample 026.

### Sample 028: Real Digit Preserved as Standalone

**Finding:** Real question digit "2" survives all stages as standalone subtitle (index 280). Stage 05 correctly preserves this digit without merging.

### Sample 031: Real Digit Merged into Sentence

**Finding:** Real question digit "1" merged into sentence prefix "1今休むのは難しいよね？" at stage 05. Same merge mechanism as sample 026, but this is a legitimate digit.

### Sample 038: Real Digit Merged into Sentence

**Finding:** Real question digit "3" merged into sentence prefix "3ようやく雨、弱まってきたByName. " at stage 05. Same merge mechanism as samples 026 and 031.

---

## Answers to User's 5 Questions

1. **Do 026/030 duplicate digits survive to final subtitles?**
   - 026: ✅ YES (subtitle 280, "22...")
   - 030: ✅ YES (but from original ASR, not duplication mechanism)

2. **If cleaned, which stage performs the cleaning?**
   - NO STAGE CLEANS the duplicate in 026
   - Stage 05 CREATES the duplicate by merging

3. **Post-cleanup timing: does the final subtitle still lose digit audio?**
   - N/A - No cleanup occurs
   - The 21ms digit is preserved but merged into the sentence

4. **Are real digits in 028/031/038 preserved?**
   - 028: ✅ YES (standalone subtitle)
   - 031: ✅ YES (merged into sentence prefix)
   - 038: ✅ YES (merged into sentence prefix)

5. **Do extreme short timestamps propagate to final subtitles?**
   - ✅ YES - 21-22ms timestamps propagate as word[0] in final subtitles
   - No stage filters out extreme short timestamps

---

## Recommendations

1. **Stage 05 merge logic** should check word confidence before merging
2. **Low-confidence digits (< 0.5)** should be filtered or flagged, not merged
3. **Stage 04c/04d** should have a mechanism to actually remove artifact digits
4. **Timestamp filtering** should consider < 50ms durations as potential artifacts

---

## Files Modified

- Created: `experiments/round11-downstream-impact-audit/stage_trace.json`
- Created: `experiments/round11-downstream-impact-audit/REPORT.md`
- Created: `experiments/round11-downstream-impact-audit/stage_trace_raw.json` (intermediate)

---

## Next Steps

Round 11 audit is complete. Awaiting user review and next instructions.

**No production code changes made** (as per Round 11 requirements: read-only investigation).