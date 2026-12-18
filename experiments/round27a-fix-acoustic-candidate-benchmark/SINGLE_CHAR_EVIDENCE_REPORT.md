# Round 27A-Fix-2F — single-character historical CTC evidence

## Scope and verdict

All three scoped samples (028, 026, 030) pass the adapter and the actual frozen
`CTCEvidenceLoader` using their original manifest recording paths. This is a
historical metadata verdict only; it does not certify the bytes of the original
recording, the exact decoded PCM, complete speech, or candidate quality.
No original evidence, frozen manifest, loader, evaluation, acoustic core,
production pipeline, or multi-character adapter was changed. No ASR/CTC model
was run. No WAV was exported. Round 23 and the true repetition controls are
outside this adapter's scope.

## Evidence and coordinates

| Sample | Original target | Historical token | Window (s) | PCM samples | CTC frames | Frame | Exact CSV time (s) | Global sample |
|---|---|---|---|---:|---:|---:|---:|---:|
| 028 | 2 | 二 | 1740.500–1741.440 | 15040 | 46 | 8 | 1740.6634782608696 | 27850616 |
| 026 | 2 | 二 | 1767.810–1769.270 | 23360 | 72 | 40 | 1768.621111111111 | 28297938 |
| 030 | 1 | 一 | 1908.540–1910.020 | 23680 | 73 | 34 | 1909.2293150684932 | 30547669 |

- 028: Round 19B V2 `recover_regions.py` references Round 19 `ctc_probs.csv`;
  it selects the maximum within the explicitly chosen token's series, not the
  maximum among different tokens. The manifest explicitly records `ctc_target_text`.
  Both scripts' paths and windows agree. Round 19 `results.txt` directly records
  15040 PCM samples, 46 frames and the rounded frame duration. The probe uses
  ffmpeg seek-window decoding, whereas recovery uses full decode and slicing.
  The two decode paths must be compared on actual PCM before candidate generation.
- 026: Round 20 `run_round20.py` declares the original digit in `TARGET_CHARS`,
  records it in `results.txt`, explicitly selects `char_data.get("二")`, and
  exports every frame in `ctc_probs.csv`. 72 contiguous frames per character
  are present. The diagnostic sample count is derived from the generator's
  rounded window slice endpoints, and the CSV time lattice corroborates that
  count. It is not an independently logged actual PCM count.
- 030: Round 21 uses the analogous explicit `char_data.get("一")` and exports
  73 contiguous frames per character. Round 22 references the very same CSV;
  its script and JSON explicitly record the same anchor (rounded time) and
  window. It is corroborating evidence, not a new CTC inference. The diagnostic
  PCM count is derived in the same way as 026, not independently logged.

For every frame in every declared character's CSV series, the adapter checks
`time = window_start + frame * diagnostic_samples / ctc_frames / 16000`,
including contiguous frame indices, full series lengths, probability range,
window membership and the text record of each token's peak. Selected anchor
records must agree with CSV times to 0.5ms and probabilities to half the last
printed decimal (six places). The normalized anchor time is the CSV value,
not the rounded TXT value or an artificially extrapolated value. The integer
coordinate is `round(time * 16000)`, matching the frozen loader.

| Sample | Local time (s) | Probability | Frame duration (ms) |
|---|---:|---:|---:|
| 028 | 0.1634782608696 | 0.999833 | 20.434782609 |
| 026 | 0.811111111111 | 0.99977475 | 20.277777778 |
| 030 | 0.6893150684932 | 0.9988966 | 20.273972603 |

The CSV schemas contain `char,frame,time,probability`, not `token_id`.
The adapter does not invent token IDs. It records this as `token_id: null`.
Historical generator MP3 paths are resolved relative to the intended generator
launch directory and compared to the frozen manifest path. Historical cwd and
source MP3/PCM digests are not established. The TXT source labels are checked
against the independently resolved generator path when present. Missing evidence
blocks; explicit inconsistencies invalidate. A normalized JSON contains the
source, sample rate, diagnostic window, original target, CTC target and selected
anchor, plus SHA256 for each consumed historical record/script. Loader failure
is propagated; successful returned anchors are the actual loader objects.

## Reproduction

From the repository root (use the actual repository venv):

```sh
.venv/bin/python -m pytest experiments/round27a-fix-acoustic-candidate-benchmark/ experiments/round26-local-acoustic-realigner/ -q
```

The three parameterized real-evidence tests call the public adapter using the
manifest fields and historical paths, and independently reload its output.
For explicit inspection of all three outputs, run:

```sh
.venv/bin/python - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, 'experiments/round27a-fix-acoustic-candidate-benchmark')
from single_char_evidence_adapter import SingleCharEvidenceAdapter
from test_single_char_evidence_adapter import arguments
root = Path.cwd()
adapter = SingleCharEvidenceAdapter(root, root / 'experiments/round27a-fix-acoustic-candidate-benchmark/normalized_single_char')
for sid in ('028', '026', '030'):
    r = adapter.adapt_evidence(**arguments(root, sid))
    print(sid, r.status, r.loader_result.status if r.loader_result else None)
    print(r.standardized_evidence_path, r.anchors, r.provenance)
PY
```

Generated JSONs are experiment artifacts, not replacements for historical
files or frozen manifest entries. They retain absolute paths for the current
local run; regenerate them in the actual repository rather than copying sandbox
paths. Next gate: verify actual full-decoded PCM and seek/slice equivalence,
then generate candidates without consulting manually accepted span boundaries.

## Tests

38 single-character tests (real samples and independent negative controls),
66 frozen loader tests, 53 evaluation tests, 46 multi-character adapter tests,
108 acoustic/CTC core tests: 311 passed in the independent environment. The
latter two suites used previously uploaded Round 24 evidence and Round 26B
source plus the previously accepted core patch. Local Mac regression remains
required. The unfinished 13-test file had nonexistent JSON fixture paths; its
valid test intents were retained in the replacement suite using real TXT/CSV
artifacts. The new suite was run after implementation, not a red-green run.
