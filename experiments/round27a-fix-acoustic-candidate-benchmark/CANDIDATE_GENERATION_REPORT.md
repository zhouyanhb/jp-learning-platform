# Fix-3B: exploratory acoustic candidate generation

The accepted Fix-3A run (20261214_170510) reported four compatible current PCM windows, 13 anchors, three full decodes, and bit-exact seek/full-slice PCM for 028. Historical PCM byte identity remains unproven. No original MP3 is available in the independent test environment.

## Runner

From the project root, use the accepted preflight report and a fresh output directory:

```bash
.venv/bin/python experiments/round27a-fix-acoustic-candidate-benchmark/candidate_generation.py \
  --preflight experiments/round27a-fix-acoustic-candidate-benchmark/pcm_preflight_runs/20261214_170510/pcm_preflight_results.json \
  --output-dir "experiments/round27a-fix-acoustic-candidate-benchmark/candidate_runs/$(date +%Y%m%d_%H%M%S)"
```

The runner reruns the frozen adapters, Loader and PCM preflight, checks source/evidence/manifest/full-PCM/window digests and complete integer anchor sequence against the accepted report, and uses the same in-memory PCM for candidate generation. A new normalization filename is allowed; changed inputs are not. All RMS groups (1%, 3%, 5%) are passed together to the frozen generator, which deduplicates bounds and preserves provenance. The diagnostic window is the accepted historical one, not a new window inferred from human labels. Default maximum adjacent region extensions: three before and three after, no extra duration cap beyond the validated window. These are exploratory settings, not optimized production parameters.

Each WAV is a contiguous integer-sample slice, mono 16000 Hz PCM16, truncation after multiplying by 32767, with explicit clipping of decoder overshoots (count reported). The WAV data and header are checked after writing; source float32 and WAV SHA256 are recorded. Per-sample WAVs are published only after checks succeed. Empty candidate sets are BLOCKED, not counted as successful recovery. Candidate details contain global and local half-open bounds, all source thresholds and regions, risk flags and hashes. Pronunciation completeness is UNASSESSED. No reference labels or manual boundaries enter generation. No model inference, evaluation, score ranking, or production modifications. True repetition controls remain separate and are not claimed as passed safety decisions.

## Independent tests

22 new tests cover actual core integration, all thresholds, global/local coordinates, full anchor hull, deduplication/provenance, empty PCM activity, invalid coordinates, WAV quantization and byte checks, overwrite protection, changed preflight inputs and an actual ffmpeg + frozen Loader + core synthetic end-to-end run. In that end-to-end test only scope discovery and adapter dispatch are substituted with a synthetic fixture; existing real-adapter regression tests remain unchanged. Tests were written after implementation. Real recording execution and listening remain pending on the user's machine.
