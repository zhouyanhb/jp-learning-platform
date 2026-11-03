# Speaker-turn shadow evaluation

The production transcript and subtitle domain models do not currently carry an acoustic speaker identity. The WhisperX adapter converts text and word timing but does not preserve external speaker labels. Existing speaker-turn candidates in sentence reconstruction come from timing and linguistic structure; they are not diarization results and may miss or invent a turn.

`experiments/speaker_turn_shadow.py` probes a bounded audio excerpt with an optionally installed pyannote model. It runs separately from the transcription pipeline, writes raw diarization intervals and provenance, and never changes sentences, subtitles, caches or automatic merge decisions. The default model requires locally available model files or an independently configured model download; `--offline` prevents downloads. Speaker labels apply only within that excerpt and cannot be compared across separate crops as person identities.

`experiments/evaluate_speaker_shadow.py` compares raw interval overlap with subtitle time ranges and a manually linked reference manifest. It verifies that the probe audio matches the final output source and that reference anchors and labelled speakers exist. It recognizes fullwidth and ASCII speaker numbers. Overlap durations and the dominant label are descriptive, not calibrated probabilities; a subtitle may overlap several speaker labels or include silence. An absent or tied dominant label is `unknown`.

Example commands, using already cached model files:

```bash
python -m experiments.speaker_turn_shadow "input/source/2024年12月N2听力.mp3" \
  --start 2295 --duration 40 --offline --output "output/jlpt-n2-shadow-exact/<new-probe>.json"
python -m experiments.evaluate_speaker_shadow \
  data/language_sentence_boundaries/speaker_turn_reference_2024_excerpt_v1.json \
  "output/jlpt-n2-shadow-exact/<new-probe>.json" --output "output/jlpt-n2-shadow-exact/<new-evaluation>.json"
```

The manifest is limited to the checked subtitle/reference anchors in one conversation; it is not a general alignment or full-dataset evaluator. The two saved diagnostic clips cover 16 adjacent cue boundaries in total. A naive dominant-overlap comparison disagreed with reference speaker transitions on five; overlap and reference timings themselves may be wrong. These are exploratory examples, not a general model error rate. In the local environment pyannote's `multiprocess` resource tracker emitted a shutdown warning after writing the outputs; successful output alone does not resolve that environment compatibility issue.

Before any production use, evaluate actual audio turn boundaries, short acknowledgements, same-speaker continuations, overlap, uncertainty and timing errors on diverse reviewed material. Preserve word and sentence text, subtitle source-range coverage, existing known-good boundaries, and an explicit unknown state. Do not turn the existing reference speaker labels into inference input or use a model label as an unconditional split or merge command.
