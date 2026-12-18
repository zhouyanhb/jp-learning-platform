# Round 27A-Fix-3A — PCM preflight

## Scope

Read-only recovery preflight for 028, 026, 030, 103. The two true repetition
controls are not included in this acoustic check. No model runs, candidate
construction, WAV exports, scoring, production changes or frozen changes.

The manifest selects the four recovery samples; the evidence formats select
which existing Adapter is used. Only Loader-validated anchors are consumed,
with their original integer global sample coordinates. The historical generator
uses `round(time * 16000)` for diagnostic window endpoints. The candidate
hull contract is a separate concern. Every anchor must be in `[lo, hi)`.

The full decode reproduces `ffmpeg -v error -i SOURCE -ac 1 -ar 16000 -f f32le pipe:1`.
The historical Round 19 probe uses `-ss START -t DURATION` before `-i`. Its
current reproduction is compared to the full-decoded slice byte for byte;
no tolerance, automatic shift, or resampling workaround is used to pass it.
A mismatch is INVALID for reuse on the full-PCM timeline. Equal lengths alone
are insufficient. Differences and hashes are recorded even if the check fails.
A shared in-memory cache decodes each source only once; source hashes are
checked before/after decode and on reuse. Full PCM and window PCM are finite
mono little-endian float32, by ffmpeg output contract and array checks.

The current file SHA256 is not an established historical source digest. The
historical CTC run's source MP3 and float32 PCM bytes have not been authenticated.
`status=OK` means *current PCM compatibility*, not a historical byte identity
certificate. `historical_pcm_identity=BLOCKED` records the separate unresolved
historical identity question. Missing current MP3/evidence blocks the current
check. Changed consumed evidence, conflicting coordinate metadata, mismatched
logged total samples, invalid PCM, and seek mismatches invalidate it. The
manifest and the Adapter-consumed evidence hashes are checked; no claim is made
that unrelated historical artifacts have been verified. Historical total count
is checked when directly present (Round 24); 026 and 030 counts were inferred
from the validated historical generator window and CSV frame lattice, not an
independent record of the actual historical PCM length.

## Independent sandbox result before real MP3 access

| Sample | Window [lo,hi) | Expected samples | Loader anchors | Adapter/Loader | PCM status |
|---|---|---:|---:|---|---|
| 028 | [27848000,27863040) | 15040 | 1 | OK/OK | BLOCKED (MP3 unavailable) |
| 026 | [28284960,28308320) | 23360 | 1 | OK/OK | BLOCKED (MP3 unavailable) |
| 030 | [30536640,30560320) | 23680 | 1 | OK/OK | BLOCKED (MP3 unavailable) |
| 103 | [3951520,3980960) | 29440 | 10 | OK/OK | BLOCKED (MP3 unavailable) |

37 new tests pass, including actual ffmpeg decoding of a synthetic WAV, four
real historical Adapter/Loader integrations and synthetic negative controls.
311 existing tests pass in the restored source environment (348 combined).
No real recording was decoded in the sandbox. The real-run JSON report is
required before any candidate generation. Tests were written after the initial
implementation, rather than as a strict red/green TDD cycle.

## Local reproduction

From the project root:

```sh
.venv/bin/python -m pytest experiments/round27a-fix-acoustic-candidate-benchmark/ experiments/round26-local-acoustic-realigner/ -q
.venv/bin/python experiments/round27a-fix-acoustic-candidate-benchmark/pcm_preflight.py \
  --output-dir "experiments/round27a-fix-acoustic-candidate-benchmark/pcm_preflight_runs/$(date +%Y%m%d_%H%M%S)"
```

The output directory must not already exist. A fresh run contains the actual
`pcm_preflight_results.json` and normalized Adapter evidence. The process exits
nonzero when any current sample is BLOCKED/INVALID or manifest changes.
Inspect every sample and the seek comparison for 028, not just the exit code.
No candidate generation is authorized by this report alone.
