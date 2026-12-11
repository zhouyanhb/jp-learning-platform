"""Apply a listened subtitle merge to an exported listening JSON and write JSON/SRT copies."""
import argparse
import json
from pathlib import Path

from jp_learning_platform.infrastructure.srt_subtitle_writer import format_srt_timestamp


def cue_identity(cue):
    return tuple(cue[key] for key in ('text', 'start_seconds', 'end_seconds', 'start_char', 'end_char'))


def apply_merge(document, review):
    if (document['schema_version'], document['source_path']) != (review['schema_version'], review['source_path']):
        raise ValueError('Source path or schema differs from the reviewed export')
    subtitles = document['subtitles']
    expected = list(map(cue_identity, review['original_cues']))
    matches = [i for i, (a, b) in enumerate(zip(subtitles, subtitles[1:]))
               if [cue_identity(a), cue_identity(b)] == expected]
    if len(matches) != 1:
        raise ValueError(f'Expected one reviewed cue pair, found {len(matches)}')
    i = matches[0]
    a, b = subtitles[i:i + 2]
    if a['source_sentence_index'] != b['source_sentence_index'] or a['end_char'] != b['start_char']:
        raise ValueError('Reviewed pair no longer covers adjacent parts of one sentence')
    sentence = next(s for segment in document['segments'] for s in segment['sentences']
                    if s['index'] == a['source_sentence_index'])
    if sentence['text'] != review['sentence_text']:
        raise ValueError('Source sentence differs from the reviewed export')
    end = review['end_seconds']
    if end < b['end_seconds'] or (i + 2 < len(subtitles) and end > subtitles[i + 2]['start_seconds']):
        raise ValueError('Reviewed end is inconsistent with the surrounding cues')
    merged = dict(a, text=a['text'] + b['text'], end_char=b['end_char'],
                  end_seconds=end, duration_seconds=end - a['start_seconds'])
    for field in ('learning_word_indexes', 'clickable_learning_word_indexes'):
        merged[field] = sorted(set(a[field] + b[field]))
    indexes, partial = [], []
    for index, word in enumerate(sentence['learning_words']):
        left, right = word['source_start_char'], word['source_end_char']
        if left is None or right is None or right <= merged['start_char'] or left >= merged['end_char']:
            continue
        indexes.append(index)
        if left < merged['start_char'] or right > merged['end_char']:
            partial.append(index)
    if indexes != merged['learning_word_indexes']:
        raise ValueError('Learning-word ranges disagree with the reviewed cue pair')
    merged['partial_learning_word_indexes'] = partial
    revised = subtitles[:i] + [merged] + subtitles[i + 2:]
    return dict(document, subtitles=[dict(cue, index=index) for index, cue in enumerate(revised, 1)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--recording', required=True)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    reviews = [row for row in json.loads(args.catalog.read_text()) if row['recording'] == args.recording]
    if len(reviews) != 1:
        parser.error('Expected one catalog entry for the recording')
    document = apply_merge(json.loads(args.input.read_text()), reviews[0])
    destination = args.output_dir / args.input.name
    document['output_path'] = str(destination)
    cues = document['subtitles']
    srt = '\n\n'.join(
        f'{cue["index"]}\n{format_srt_timestamp(cue["start_seconds"])} --> '
        f'{format_srt_timestamp(cue["end_seconds"])}\n{cue["text"]}' for cue in cues
    ) + '\n'
    args.output_dir.mkdir(parents=True)
    destination.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n')
    destination.with_suffix('.srt').write_text(srt)


if __name__ == '__main__':
    main()
