# Subtitle Merger Stage

The subtitle merger stage is the workflow boundary for combining built
subtitles before readability optimization.

## Stage Contract

`SubtitleMergerStage` accepts a configured `SubtitleMerger`. The merger is a
protocol implemented by infrastructure, plugin, or application adapters and
receives a `SubtitleMergeRequest` containing:

- the source audio path from the current document
- the pipeline working directory
- the pipeline run identifier
- the current repaired segments
- the current built subtitles

The merger returns a `SubtitleMerge`.

## Merge Output

`SubtitleMerge` contains the source path and merged domain `Subtitle` objects.
Local conservative merging only combines cues from the same source sentence
with adjacent source ranges. The current `Subtitle` model carries no speaker
identifier, so the merger cannot independently detect a speaker change inside
that sentence. It also preserves terminal punctuation and refuses a merge whose combined time
range exceeds the configured maximum duration, even when its character count
would otherwise fit.
The stage validates that:

- the document already has subtitles to merge
- the merger returns `SubtitleMerge`
- the returned source path matches the request source path
- at least one subtitle is produced

After validation, the stage writes the merged subtitles into a new immutable
`Document` on the next `PipelineContext`. Existing segments are preserved so
later stages can optimize and validate subtitles with access to the transcript
context.

## Boundary

The workflow stage does not decide merge heuristics, timing thresholds, or
readability constraints. Those responsibilities belong to the configured
`SubtitleMerger` and later dedicated pipeline stages.
