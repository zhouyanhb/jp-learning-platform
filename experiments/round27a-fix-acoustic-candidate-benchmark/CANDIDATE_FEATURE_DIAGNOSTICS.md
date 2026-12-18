# Round 28A — candidate feature diagnostics

This is exploratory feature collection, not a candidate ranking model. Round 27A
remains frozen. The four recovery samples and fourteen reviewed candidates are
not independent validation data. The two repetition controls are not executed.

## Measurement contract

Use the accepted preflight and candidate reports, verify the manifest and report
hashes, compare preflight records, check historical evidence hashes, decode the
current recordings once per source, and verify full/window/candidate PCM digests
and actual exported WAV bytes. Historical PCM byte identity remains unproven.
The run refuses changed or missing inputs and never overwrites an output file.

Features use the original float32 diagnostic window, not the quantized WAV.
Measure integer anchor margins, candidate duration, RMS, peak amplitude, zero
crossing rate, and the fraction of Hann-windowed, mean-removed spectral energy
at 3 kHz and above. The RMS normalization denominator is the peak RMS over
20ms windows with 10ms hops inside the diagnostic window (not a candidate's
own peak). At each edge measure 10/20/40/80ms inside and outside, without
padding or silently truncating. Missing context and undefined ratios are null.
For every strictly nested pair measure the exact added head/tail separately,
including intervening gaps. These are diagnostic scales, not tuned thresholds.

Manual labels are joined by sample ID, candidate ID, WAV hash, coordinates and
report hash after feature extraction, never passed into feature extraction.
The latest review labels are kept separate from the immutable Manifest. In
particular 103/candidate_000 was previously complete but now marked
truncated_end; neither record is overwritten. A high-frequency feature is not
proof of a fricative, and activity outside a boundary is not proof of target
speech. No candidate score, selection, ASR/CTC inference or production edit.

## Next step

Examine positive/negative nested pairs, then design a conservative ranking
hypothesis. Include independent examples with extra speech, head truncation,
low-energy tails and adjacent genuine repetitions before tuning or claiming
generalization. Refuse automatic decisions when evidence is insufficient.
