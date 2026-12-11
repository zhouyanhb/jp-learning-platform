"""Read-only phonetic tail experiment; never edits formal subtitle files.

Prepare: PYTHONPATH=src python -m experiments.replay_subtitle_tail_boundaries
  prepare OUTPUT.json NEW_DIRECTORY [--indices 1 2 ...]
Run: ... run NEW_DIRECTORY
Compare saved outputs without MFA: ... compare NEW_DIRECTORY

The two windows use the same complete pair text, with different outer margins.
Agreement is repeatability evidence, not proof of speech ownership. Every
candidate remains pending listening; this module is not a production timing rule.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess

FRAME_SECONDS = .01
LEVELS_DBFS = (-45, -50, -55)
AGREEMENT_SECONDS = 2 * FRAME_SECONDS
WINDOW_MARGINS = (.35, .70)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_new(path, payload):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)


def aligned_edges(payload, left_tokens, right_tokens, origin):
    """Require exact complete word labels and a finite spoken phone at each edge."""
    tiers = payload.get('tiers', {})
    words = [entry for entry in tiers.get('words', {}).get('entries', []) if entry[2]]
    if not left_tokens or not right_tokens or [w[2] for w in words] != left_tokens + right_tokens:
        return None
    if any(not math.isfinite(t) or t < 0 for w in words for t in w[:2]):
        return None
    if any(w[0] >= w[1] for w in words) or any(a[1] > b[0] + 1e-5 for a, b in zip(words, words[1:])):
        return None
    phones = tiers.get('phones', {}).get('entries', [])
    def edge(word, last):
        inside = [p for p in phones if p[2] and p[0] >= word[0] - 1e-5 and p[1] <= word[1] + 1e-5]
        if not inside or any(not math.isfinite(t) or t < 0 for p in inside for t in p[:2]):
            return None
        if any(p[0] >= p[1] for p in inside) or any(a[1] > b[0] + 1e-5 for a, b in zip(inside, inside[1:])):
            return None
        target = inside[-1] if last else inside[0]
        if target[2].partition('_')[0] in {'sil', 'spn', '<unk>'}:
            return None
        return origin + target[1 if last else 0]
    final_end = edge(words[len(left_tokens) - 1], True)
    following_start = edge(words[len(left_tokens)], False)
    if final_end is None or following_start is None or final_end >= following_start:
        return None
    return dict(left_end=final_end, right_start=following_start)


def assess(case, observations, quiet_at):
    """Uniform hypothesis: agree on both edges and end inside measured quiet.

    Keep already quiet endpoints. No universal padding or subtraction. Restrict
    changes to the final spoken word and before the next independently mapped
    onset. Those tests only qualify a candidate for listening.
    """
    result = dict(status='unresolved', candidate_end=None)
    if len(observations) != 2 or any(o is None for o in observations):
        return dict(result, reason='missing_or_unmappable_alignment')
    if len({tuple(w['window']) for w in case['windows']}) != 2:
        return dict(result, reason='same_window_not_independent')
    if any(max(o[key] for o in observations) - min(o[key] for o in observations) > AGREEMENT_SECONDS + 1e-8
           for key in ('left_end', 'right_start')):
        return dict(result, reason='windows_disagree')
    proposed = max(o['left_end'] for o in observations)
    next_onset = min(o['right_start'] for o in observations)
    old = case['left']['end_seconds']
    if not (case['final_word_start'] < proposed < next_onset
            and proposed < case['right']['end_seconds']
            and next_onset <= case['right']['end_seconds']):
        return dict(result, reason='outside_terminal_speech_region')
    if abs(proposed - old) <= AGREEMENT_SECONDS:
        return dict(status='unchanged', candidate_end=None, reason='within_frame_tolerance')
    old_quiet = quiet_at(old)
    if old_quiet is None:
        return dict(result, reason='original_endpoint_not_measurable')
    if old_quiet:
        return dict(status='unchanged', candidate_end=None, reason='original_endpoint_already_quiet')
    if quiet_at(proposed) is not True:
        return dict(result, reason='candidate_not_quiet_at_all_frozen_levels')
    return dict(status='candidate_pending_listening', candidate_end=round(proposed, 6),
                direction='shorten' if proposed < old else 'extend',
                following_onset=round(next_onset, 6), reason='two_window_phonetic_edges_and_quiet_endpoint')


def prepare(output, destination, indices):
    from jp_learning_platform.infrastructure.japanese_word_normalizer import SudachiMorphologicalAnalyzer
    document = read(output)
    source = Path(document['source_path']).resolve()
    if not source.is_file():
        raise ValueError('Source audio is missing')
    cues = document['subtitles']
    available = {c['index'] for c in cues[:-1]}
    if indices is not None and (not indices or set(indices) - available):
        raise ValueError('Every selected cue must have a following cue')
    analyzer = SudachiMorphologicalAnalyzer()
    cases = []
    sentences = [s for g in document['segments'] for s in g['sentences']]
    for left, right in zip(cues, cues[1:]):
        if indices is not None and left['index'] not in indices:
            continue
        if right['index'] != left['index'] + 1:
            continue
        sentence = sentences[left['source_sentence_index']]
        # Avoid partial sentence tails: a final word from the rest of the
        # sentence would not describe this cue's terminal speech.
        if left['end_char'] != len(sentence['text']):
            continue
        lexical = [w for w in sentence['words'] if any(c.isalnum() for c in w['text'])]
        if not lexical:
            continue
        tokens = [[m.surface for m in analyzer.analyze(c['text'])
                   if m.surface.strip() and m.part_of_speech[0] not in {'補助記号', '空白'}]
                  for c in (left, right)]
        if not all(tokens):
            continue
        cases.append(dict(id=str(left['index']), left=left, right=right,
                          final_word_start=lexical[-1]['start_seconds'],
                          left_tokens=tokens[0], right_tokens=tokens[1], windows=[]))
    if not cases:
        raise ValueError('No complete sentence-tail pairs selected')
    destination.mkdir(parents=True, exist_ok=False)
    for condition, margin in enumerate(WINDOW_MARGINS):
        corpus = destination / f'window-{condition}' / 'corpus'
        corpus.mkdir(parents=True)
        for case in cases:
            lo = max(0., case['left']['start_seconds'] - margin)
            hi = case['right']['end_seconds'] + margin
            wav, lab = (corpus / f"{case['id']}.{suffix}" for suffix in ('wav', 'lab'))
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-n', '-ss', str(lo), '-i', str(source),
                            '-t', str(hi - lo), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(wav)],
                           check=True, capture_output=True)
            lab.write_text(' '.join(case['left_tokens'] + case['right_tokens']) + '\n', encoding='utf-8')
            case['windows'].append(dict(window=[lo, hi], corpus=str(corpus.resolve()),
                aligned=str((corpus.parent / 'aligned' / f"{case['id']}.json").resolve()),
                wav_sha256=sha(wav), lab_sha256=sha(lab)))
    write_new(destination / 'manifest.json', dict(source=str(source), source_sha256=sha(source),
        subtitle_output=str(output.resolve()), subtitle_sha256=sha(output), cases=cases,
        frozen=dict(margins=WINDOW_MARGINS, frame_ms=10, levels_dbfs=LEVELS_DBFS,
                    agreement_seconds=AGREEMENT_SECONDS), script_sha256=sha(__file__)))


def verify(manifest):
    if sha(manifest['source']) != manifest['source_sha256'] or sha(manifest['subtitle_output']) != manifest['subtitle_sha256']:
        raise ValueError('Source or subtitle identity changed')
    if manifest['script_sha256'] != sha(__file__):
        raise ValueError('Frozen experiment code changed; prepare a new experiment')
    for case in manifest['cases']:
        for w in case['windows']:
            for suffix in ('wav', 'lab'):
                if sha(Path(w['corpus']) / f"{case['id']}.{suffix}") != w[f'{suffix}_sha256']:
                    raise ValueError('Prepared corpus changed')


def compare(directory):
    import numpy as np
    from jp_learning_platform.infrastructure.short_response_timing import decode_audio_window
    manifest = read(directory / 'manifest.json');verify(manifest)
    results = []
    for case in manifest['cases']:
        observations = []
        for w in case['windows']:
            payload = read(w['aligned']) if Path(w['aligned']).is_file() else None
            observations.append(aligned_edges(payload, case['left_tokens'], case['right_tokens'], w['window'][0]) if payload else None)
        def quiet_at(t):
            samples = decode_audio_window(Path(manifest['source']), t, t + FRAME_SECONDS)
            if samples is None or len(samples) < 160:
                return None
            rms = float(np.sqrt(np.mean(samples[:160].astype('float64') ** 2)))
            return all(rms < 10 ** (level / 20) for level in LEVELS_DBFS)
        results.append(dict(id=case['id'], observations=observations, **assess(case, observations, quiet_at)))
    write_new(directory / 'comparison.json', dict(results=results, production_changed=False,
              note='Every candidate requires listening and unseen-recording validation. No automatic acceptance.'))


def run(directory):
    from tempfile import TemporaryDirectory
    from jp_learning_platform.workflow.automatic_subtitle_onset_stage import check_automatic_subtitle_onset_dependencies, _MfaSession
    manifest = read(directory / 'manifest.json');verify(manifest)
    executable = check_automatic_subtitle_onset_dependencies()
    for i in range(2):
        if (directory / f'window-{i}' / 'aligned').exists():
            raise ValueError('Alignment output already exists')
    with TemporaryDirectory(prefix='jp-tail-evidence-') as temporary:
        with _MfaSession(executable, Path(temporary)) as session:
            for i in range(2):
                session.align([dict(corpus=str((directory / f'window-{i}' / 'corpus').resolve()),
                    output=str((directory / f'window-{i}' / 'aligned').resolve()),
                    temporary=str((directory / f'window-{i}' / 'mfa').resolve()))], f'window-{i}')
    compare(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('prepare');p.add_argument('output', type=Path);p.add_argument('directory', type=Path)
    p.add_argument('--indices', type=int, nargs='+')
    for name in ('run', 'compare'):
        commands.add_parser(name).add_argument('directory', type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'prepare':prepare(args.output, args.directory, args.indices)
        elif args.command == 'run':run(args.directory)
        else:compare(args.directory)
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(2, str(error) + '\n')
    except RuntimeError as error:
        parser.exit(3, str(error) + '\n')


if __name__ == '__main__':
    main()
