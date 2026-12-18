# Round 28C — CTC candidate competition diagnostics

Scope: the 14 Round 27A reviewed recovery candidates, not the separate 30-context validation pool. No model training, candidate selection, transcript editing, threshold fitting, or pipeline integration. Manual review is attached after scoring; the frozen manifest is unchanged (including the 103 historical/current label disagreement).

## Invocation from repository root

```sh
DIR=experiments/round27a-fix-acoustic-candidate-benchmark
.venv/bin/python "$DIR/ctc_candidate_competition.py" \
  --candidates "$DIR/candidate_runs/20261214_171132/candidate_details.json" \
  --review "$HOME/Downloads/round27a_candidate_review_20261214_171132.json" \
  --output "$DIR/ctc_competition_runs/$(date +%Y%m%d_%H%M%S)/ctc_competition_results.json"
```

Uses the same WhisperX Japanese alignment loader and raw mono 16 kHz float32 input convention as Round 18 V2. Model is loaded once, in CPU eval/inference mode. Source and model state digests, dictionary/config digests, package versions, emission digests and actual convolution geometry are recorded. Unsupported model geometry, OOV or incompatible input hashes fail closed. No claim that the current model is byte-identical to an old model whose weight hash was never captured.

Input validation uses frozen PCM preflight, candidate report and review binding helpers, redecodes each unique recording, checks actual candidate float32 PCM and WAV bytes, and verifies the historical evidence digests. No WAV resampling or mutation. Target tokens come from the ordered verified anchors (including the established Japanese CTC representations of digits). The script does not silently substitute OOV tokens.

## Measurements

- Independently infer each exact candidate crop. Record log P(blank), log P(target), log P(target repeated twice), target-vs-blank/double differences, and target log probability per frame. Blank/double are limited comparison hypotheses, not comprehensive competing speech transcripts. Raw log probabilities and normalized variants across different crop lengths are descriptive, not calibrated comparable quality scores; input context changes as the crop changes.
- Infer the full diagnostic window once per sample. On the same emission tensor, restrict nonblank target emissions to frames whose convolution centers (or entire convolution supports) lie inside the candidate half-open sample range. Outside frames retain their original blank probabilities; no renormalization. Reuse Round 26 CTC forward probability. Record log restricted mass and fraction relative to the full target mass. The actual neural emission has contextual receptive fields beyond the frontend convolution support; this geometry is not proof of phoneme boundaries. The restricted fraction is the conditional CTC path mass under the allowed-frame constraint, not a probability of pronunciation completeness. It is necessarily nondecreasing for nested spans, hence must not be used alone to select a longest span. Impossible paths retain explicit status and JSON null for nonfinite log values. A short crop is blocked, not padded.
- A full target path in both the short and long candidate may be nearly saturated even if a human hears missing phonemes. The objective is to detect such limitations, including 030 and 103, rather than force a favorable result.

Expected 4 full-window and 14 crop forward passes if all inputs/model geometry support the crops. Three unique recording decodes. No Whisper transcription or new alignment of the independent pool. If the report cannot be produced, retain the terminal error; do not alter target text to bypass it.

## Acceptance

Run the existing suite plus the new tests. Synthetic tests enumerate CTC paths (including repeated tokens), check masking and nested monotonicity, strict token lookup, unsupported shapes/geometry, short crops and report/WAV integrity with an injected backend. These tests do not validate actual WhisperX model behavior or the 14 real inference results. Inspect the real report before deciding whether CTC measurements are useful. The 30-context pool needs candidate-level audio labels before independent scoring validation; true repetition and extra-speech safety decisions remain separate.
