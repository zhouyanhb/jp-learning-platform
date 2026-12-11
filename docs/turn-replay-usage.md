# Subtitle-boundary diagnostic replay

Run from the repository root. The input must be a successful saved `transcript-anomaly-analysis` or `transcript-omission-shadow` artifact immediately before sentence boundary resolution. Choose an empty output directory. The tool replays the saved segments with the current code's default diagnostic stages; it does not rerun transcription, homophone correction, reviewed timing or the complete original pipeline. It is not a production reproduction.

Audio example:

```bash
python -m experiments.replay_turn_dataset \
  --input-stage /path/to/pre-boundary-stage.json \
  --source /path/to/input.mp3 \
  --output-dir /path/to/new-output-directory \
  --code-snapshot /path/to/code-snapshot.zip
```

Video example (a video source always needs the extracted audio used by the input artifact; `--audio` is rejected-if-missing for `.mp4`, `.mkv`, `.mov`, `.webm`, `.m4v` and `.avi`):

```bash
python -m experiments.replay_drama \
  --input-stage /path/to/pre-boundary-stage.json \
  --source /path/to/video.mp4 \
  --audio /path/to/extracted-audio.wav \
  --output-dir /path/to/new-output-directory \
  --code-snapshot /path/to/code-snapshot.zip
```

The manifest records SHA-256 for the input stage, original source, processing audio, optional code snapshot and produced files; Python and selected dependency versions; explicit arguments and stage names. Missing snapshots are `null` and marked not provided.

Code identity has three separate parts, none of them a proof:

- `code.git` describes the working directory only. `loaded_package_inside_git_toplevel` says whether the imported package lies inside that repository; when it does not (for example code loaded through `PYTHONPATH`), the Git commit and status do not describe the code that ran. When it does, that only says the path lies inside the repository; it does not show the files equal the commit or a supplied snapshot.
- `code.loaded` lists the package modules that were loaded, each with its file path and SHA-256, an aggregate digest, the collection time (taken after the run, so every imported module is included) and `PYTHONPATH`. It covers only files still in `sys.modules` when collected, and cannot show that disk bytes equal the bytes loaded, and it does not cover unloaded code, native libraries, model files or files replaced during the run.
- `code.snapshot_vs_loaded_code` compares a supplied zip snapshot with the loaded module files (`all_loaded_modules_match`, `differs`, `incomplete`). Patches and other formats are `not_checked`; a zip that cannot be read is `unavailable`; entries with the same path and different content make the module `ambiguous` (the comparison is `incomplete`); configuration files and dependencies are never compared. Include untracked and ignored code and configuration in the snapshot; Git status does not list ignored files.

`stage_configuration` records each stage's serializable configuration and cumulative fingerprint from the pipeline's own cache-fingerprint mechanism, under the replay's own namespace (not comparable with production fingerprints), plus the state that mechanism cannot see: skipped collection, underscore and token fields, and objects hashed by class source only. Absence of a listed gap is not proof of coverage, and module-level helper functions remain visible only through `cache_fingerprint_identity`.

Artifact source and extracted audio paths are checked by content when those paths remain available locally. A mismatch rejects the replay; unavailable recorded paths are `unknown`, not proof of identity. Even matches do not prove the artifact's full lineage or that video extraction produced the audio. For video the original source may be unavailable after relocation; record that uncertainty and independently verify the extraction. Audio-dependent processing uses `--audio`, and exported filenames/source fields may use the extracted-audio path. An output directory must be empty to avoid overwrites. Errors during processing are recorded as failed in the manifest.

Evidence collected after the run is best effort: a failure there is recorded as `unavailable` in the manifest and never replaces the run's own error.
