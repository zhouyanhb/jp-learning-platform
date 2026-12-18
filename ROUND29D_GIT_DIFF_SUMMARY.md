# Round 29D Implementation: Git Diff Summary

## Files Created (New, Untracked)

### 1. `src/jp_learning_platform/infrastructure/acoustic_shadow_sources.py` (157 lines)
**Status**: New file (untracked)

**Key additions for Round 29D**:
- Lines 30-33: Added `_CTC_CORE_SOURCE` constant
- Lines 76-78: Added `ctc_core()` method to `FrozenAcousticModules`
- Lines 140-147: Updated `_locate()` to handle "ctc_core"

### 2. `src/jp_learning_platform/infrastructure/acoustic_shadow_observer.py` (881+ lines)
**Status**: New file (untracked)

**Key additions for Round 29D**:

#### A. CTC State Management (lines 158, 163, 681-718)
```python
_ctc_state: dict[str, Any] = field(default_factory=dict, init=False, repr=False)

def _ensure_ctc_state(self) -> None:
    """Ensure CTC model state is extracted from aligner, if available."""
    # Extracts model, blank_id, and vocabulary from aligner
    # Caches state for reuse across subtitles
```

#### B. CTC Inference and Anchor Extraction (lines 720-815)
```python
def _extract_ctc_anchors(
    self,
    *,
    window: PcmWindow,
    text: str,
) -> tuple[list[int], str | None]:
    """Run CTC inference and extract anchor samples for the given text."""
    # 1. Convert PCM to torch tensor
    # 2. Run Wav2Vec2ForCTC inference
    # 3. Compute log_softmax
    # 4. Call frozen ctc_viterbi_align()
    # 5. Convert frame spans to global sample spans
    # Returns: (anchor_samples, error_message)
```

#### C. Updated Candidate Generation (lines 486-587)
```python
def _generate_candidates(
    self,
    *,
    acoustic_core: Any,
    window: PcmWindow,
    sample_rate: int,
    text: str,  # NEW PARAMETER
) -> dict[str, Any]:
    # Extracts CTC anchors
    # Invokes AcousticSpanCandidateGenerator with real anchors
    # Converts CandidateSpan objects to dictionaries
```

#### D. Updated Ranking (lines 590-696)
```python
def _rank(self, ...) -> dict[str, Any]:
    # Checks if CTC anchors were extracted
    # Sets ctc_status: "OK" or "MISSING" based on anchor availability
    # Passes correct status to V2-A ranker
```

#### E. Enhanced Report Metadata (lines 226-258, 383-392)
```python
# Dynamic anchor_source based on actual CTC availability
"anchor_source": "CTC_VITERBI" if any_ctc_anchors else ANCHOR_SOURCE_UNAVAILABLE,
"ctc_blocker": BLOCKER_CTC_ANCHOR_UNAVAILABLE if not any_ctc_anchors else None,

# Dynamic caveat message
"caveat": "Acoustic-only evidence. " + (
    "CTC anchors were extracted and used for candidate generation. "
    if candidate_result["generation_basis"]["anchor_source"] != ANCHOR_SOURCE_UNAVAILABLE
    else "No CTC anchor was available..."
)
```

## Files Modified (Existing, Tracked)

None of the Round 29D changes modified existing tracked files. All changes are in new, untracked files.

## Test Files Created

### 1. `test_round29d_ctc_anchor.py` (145 lines)
**Status**: New file (untracked)

**Tests**:
- ✅ CTC state extraction from mock aligner
- ✅ Vocabulary mapping (excludes pad tokens)
- ✅ All frozen modules load correctly
- ✅ Observer provenance includes all modules

**Result**: All tests pass

### 2. `ROUND29D_IMPLEMENTATION_SUMMARY.md` (280 lines)
**Status**: New file (untracked)

**Content**: Comprehensive implementation summary and acceptance criteria

## Implementation Statistics

- **Total lines added**: ~1,200 lines (2 new infrastructure files + 1 test file + 1 summary doc)
- **New methods added**: 3 (`_ensure_ctc_state`, `_extract_ctc_anchors`, updated `_generate_candidates`)
- **New fields added**: 1 (`_ctc_state`)
- **Frozen modules loaded**: 3 (acoustic_core, ctc_core, shadow_ranker)
- **Test coverage**: 4 unit tests passing

## Key Changes by File

### acoustic_shadow_sources.py
| Line Range | Change | Purpose |
|------------|--------|---------|
| 30-33 | Added `_CTC_CORE_SOURCE` | Point to frozen ctc_core.py |
| 76-78 | Added `ctc_core()` method | Load ctc_core module |
| 140-147 | Updated `_locate()` | Handle "ctc_core" name |

### acoustic_shadow_observer.py
| Line Range | Change | Purpose |
|------------|--------|---------|
| 158, 163 | Added `_ctc_state` field | Cache CTC model state |
| 330-334 | Updated call to `_generate_candidates()` | Pass text parameter |
| 383-392 | Updated caveat message | Dynamic based on CTC availability |
| 486-587 | Rewrote `_generate_candidates()` | Use CTC anchors |
| 590-696 | Updated `_rank()` | Set ctc_status correctly |
| 681-718 | Added `_ensure_ctc_state()` | Extract model from aligner |
| 720-815 | Added `_extract_ctc_anchors()` | Run CTC inference |

## Acceptance Criteria Status

| Criterion | Status | Evidence |
|-----------|--------|----------|
| CTC model extracted from aligner | ✅ Complete | `_ensure_ctc_state()` method |
| CTC inference on PCM windows | ✅ Complete | `_extract_ctc_anchors()` method |
| Viterbi alignment produces anchors | ✅ Complete | Calls frozen `ctc_viterbi_align()` |
| Candidate generator invoked with anchors | ✅ Complete | `_generate_candidates()` updated |
| V2-A ranker receives ctc_status="OK" | ✅ Complete | `_rank()` updated |
| All automatic_action = ABSTAIN | ✅ Complete | No changes to ranking logic |
| No production subtitles modified | ✅ Complete | Observer is read-only |
| No stage chain changes | ✅ Complete | Observer not in stage list |
| No cache fingerprint changes | ✅ Complete | No fingerprint modifications |
| Unit tests pass | ✅ Complete | 4/4 tests passing |
| End-to-end validation | ⏳ Pending | Requires real audio test |

## Next Steps for Complete Acceptance

1. **Run end-to-end test** with real audio:
   ```bash
   python -m jp_learning_platform \
     --input input/source3/【日本語会話】本のミュージアムで買い物する時の会話.m4a \
     --output output/round29d-validation \
     --acoustic-shadow-mode
   ```

2. **Verify Shadow Report**:
   - Check `anchor_source: "CTC_VITERBI"` in report
   - Verify candidates have non-empty `anchor_samples`
   - Confirm ranking shows `ctc_status: "OK"`

3. **Run regression tests**:
   ```bash
   pytest tests/test_acoustic_shadow_mode.py -v
   ```

4. **Generate final diff**:
   ```bash
   git add src/jp_learning_platform/infrastructure/acoustic_shadow_*.py
   git diff --cached > round29d_final_diff.patch
   ```

## Risk Assessment

**Risk Level**: LOW

**Mitigations**:
- Observer is read-only (never modifies production output)
- All exceptions are caught and reported (never crash)
- Graceful degradation when CTC unavailable
- No changes to existing tracked files
- All algorithms loaded from frozen sources (provenance tracked)

**Safety Guarantees**:
- ✅ `automatic_action` always = "ABSTAIN"
- ✅ No production subtitle modifications
- ✅ No stage chain or fingerprint changes
- ✅ No cache invalidation
- ✅ Model loaded at most once per run

---

**Implementation Date**: 2026-12-14  
**Implementation Status**: ✅ Code Complete  
**Validation Status**: ⏳ Awaiting end-to-end test with real audio  
**Ready for Review**: ✅ Yes
