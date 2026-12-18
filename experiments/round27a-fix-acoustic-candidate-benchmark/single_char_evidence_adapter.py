"""Read-only adapter for the historical single-character probe/recovery schemas.

No inference, audio decoding, or reference/candidate boundaries are used.
The CSV is the full exported per-character frame series, not a list of peaks.
Paths in old generators were cwd-relative; the intended launch directory is
assumed to be the generator directory, as in the multi-character adapter.
OK means historical metadata validated, not historical PCM identity verified.
"""
import ast
import csv
import hashlib
import io
import json
import math
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ctc_evidence_loader import CTCEvidenceLoader, CoordinateContext
from historical_evidence_adapter import (
    AdapterStatus as SingleCharAdapterStatus, EvidenceError,
    _blocked, _invalid, _read, _json, _required_text, _integer, _finite,
)


@dataclass
class SingleCharEvidenceResult:
    sample_id: str
    target_text: str
    status: SingleCharAdapterStatus
    anchors: list = field(default_factory=list)
    evidence_paths: list = field(default_factory=list)
    ctc_target: str | None = None
    frame_duration: float | None = None
    coordinate_context: CoordinateContext | None = None
    standardized_evidence_path: Path | None = None
    loader_result: object = None
    provenance: dict = field(default_factory=dict)


def _script(raw, path):
    """Inspect static generator declarations; never import or execute scripts."""
    tree = ast.parse(raw.decode('utf-8'))
    values = {}
    def literal(node):
        if isinstance(node, ast.Name) and node.id in values:
            return values[node.id]
        if isinstance(node, ast.BinOp):
            a, b = literal(node.left), literal(node.right)
            if type(a) in (int, float) and type(b) in (int, float):
                if isinstance(node.op, ast.Add): return a + b
                if isinstance(node.op, ast.Sub): return a - b
                if isinstance(node.op, ast.Div): return a / b
                if isinstance(node.op, ast.Mult): return a * b
            raise ValueError('Unsupported static arithmetic')
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'Path' and len(node.args) == 1 and not node.keywords:
            return Path(ast.literal_eval(node.args[0]))
        return ast.literal_eval(node)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    try: values[t.id] = literal(node.value)
                    except (ValueError, TypeError, SyntaxError): values.pop(t.id, None)
    recording = values.get('MP3_PATH')
    if not isinstance(recording, Path): _blocked('Missing generator MP3_PATH')
    decoder = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ('decode_audio_window','decode_full_audio')]
    if len(decoder) != 1: _blocked('Unsupported decoder declaration')
    command_lists = [[e.value if isinstance(e, ast.Constant) else None for e in n.elts] for n in ast.walk(decoder[0]) if isinstance(n, ast.List)]
    commands = [a for a in command_lists if a and a[0] == 'ffmpeg']
    if len(commands) != 1:
        _blocked('Cannot establish unique ffmpeg decoder')
    command = commands[0]
    for flag, expected in (('-ar','16000'),('-ac','1'),('-f','f32le')):
        if command.count(flag) != 1 or command.index(flag)+1 >= len(command):
            _blocked(f'Missing or ambiguous decoder option {flag}')
        if command[command.index(flag)+1] != expected:
            _invalid(f'Generator decoder {flag} conflicts with expected {expected}')
    prefix = 'WINDOW' if decoder[0].name == 'decode_audio_window' else 'DIAGNOSTIC_WINDOW'
    start = _finite(values.get(prefix+'_START'), 'generator window start')
    end = _finite(values.get(prefix+'_END'), 'generator window end')
    if not 0 <= start < end: _invalid('Invalid generator window')
    stmts = {ast.dump(n, include_attributes=False) for n in ast.walk(tree) if isinstance(n, ast.Assign)}
    def has(line): return ast.dump(ast.parse(line).body[0], include_attributes=False) in stmts
    return values, (path.parent / recording).resolve(), start, end, has, prefix


def _one(pattern, text, label):
    matches = re.findall(pattern, text, re.M)
    if not matches: _blocked(f'Missing {label}')
    if len(matches) != 1: _invalid(f'Ambiguous {label}')
    return matches[0]


def _rounded(actual, recorded, digits, label):
    # Historical text was formatted with .3f or .6f; CSV retains precision.
    if not math.isfinite(float(recorded)) or abs(actual-float(recorded)) > 0.5 * 10**(-digits) + 1e-10:
        _invalid(f'{label} conflicts with historical rounded record')


def _series(raw, chars):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8')), strict=True)
    if reader.fieldnames != ['char','frame','time','probability']: _invalid('Invalid CTC CSV schema')
    groups = {c: [] for c in chars}
    for row in reader:
        if None in row or any(v is None or v == '' for v in row.values()): _invalid('Malformed CTC CSV row')
        char = row['char']
        if char not in groups: _invalid('Unexpected CTC character')
        frame = int(row['frame']); time = _finite(float(row['time']), 'CSV time'); prob = _finite(float(row['probability']), 'CSV probability')
        if frame != len(groups[char]) or not 0 <= prob <= 1: _invalid('Invalid or noncontiguous CTC frame/probability')
        groups[char].append((frame,time,prob))
    counts = {len(g) for g in groups.values()}
    if 0 in counts: _blocked('Missing CTC frame series')
    if len(counts) != 1: _invalid('Inconsistent CTC frame counts')
    return groups, counts.pop()


class SingleCharEvidenceAdapter:
    def __init__(self, base_path='.', output_dir=None):
        self.base_path = Path(base_path).resolve()
        self.output_dir = Path(output_dir).resolve() if output_dir is not None else None
        self.loader = CTCEvidenceLoader(str(self.base_path))

    def adapt_evidence(self, sample_id, target_text, source_audio=None, *, txt_path=None,
                       generator_path=None, ctc_target_text=None, secondary_json_path=None,
                       secondary_generator_path=None, expected_sample_rate=16000):
        originals = {}
        def read(path):
            p = (self.base_path / Path(path)).resolve()
            if p not in originals: originals[p] = _read(p)
            return p, originals[p]
        def reject(status, reason):
            return SingleCharEvidenceResult(sample_id,target_text,SingleCharAdapterStatus(status,reason),evidence_paths=[str(p) for p in originals])
        try:
            _required_text(target_text,'target_text'); _required_text(source_audio,'source_audio')
            if len(target_text) != 1: _invalid('Expected single-character target')
            if _integer(expected_sample_rate,'expected_sample_rate',1) != 16000: _invalid('Expected 16000Hz coordinate rate')
            if not txt_path or not generator_path: _blocked('Missing results.txt or generator')
            tp, tr = read(txt_path); text = tr.decode('utf-8')
            gp, gr = read(generator_path)
            if tp.parent != gp.parent: _blocked('Generator and primary record must share experiment directory')
            v, recording, start, end, has, prefix = _script(gr,gp)
            if recording != (self.base_path / source_audio).resolve(): _invalid('Historical generator recording conflicts with manifest')
            upstream = v.get('CTC_PROBS_CSV')
            if upstream is not None:
                # Recovery consumes an earlier probe's CSV. Check both scripts and both records.
                if not isinstance(upstream, Path): _blocked('Unsupported upstream CSV path')
                cp, cr = read(gp.parent / upstream)
                pp, pr = read(cp.parent / 'probe.py'); pt, ptr = read(cp.parent / 'results.txt')
                pv, prec, ps, pe, phas, pprefix = _script(pr,pp)
                if (recording,start,end) != (prec,ps,pe): _invalid('Upstream recording/window conflict')
                if not has('ctc_chars = read_ctc_probs(CTC_PROBS_CSV)'): _blocked('Unverified upstream CSV consumption')
                selected = _one(r'^  Character: (\S+)\s*$', text, 'selected character')
                if not any(has(f'{name} = ctc_chars[{selected!r}]') for name in ('er_frame_data',)):
                    _blocked('No generator selection evidence')
                if ctc_target_text is None: _blocked('Missing explicit manifest CTC mapping for probe/recovery')
                anchor_record = _one(r'^CTC Anchor:\s*\n  Character: (\S+)\s*\n  Frame: (\d+)\s*\n  Time: (\d+\.\d{3})s\s*\n  Probability: (\d+\.\d{6})\s*$', text,'CTC anchor')
                probe_text = ptr.decode('utf-8')
                w = _one(r'^Window: (\d+\.\d{3}) ~ (\d+\.\d{3})s$',probe_text,'probe window')
                logged_n = int(_one(r'^Audio length: (\d+) samples',probe_text,'probe PCM count'))
                logged_frames, logged_ms = _one(r'^CTC frames: (\d+) \((\d+\.\d{3})ms per frame\)$',probe_text,'probe frame count')
                formula = phas; formula_prefix = pprefix; chars = pv.get('TARGET_CHARS')
                peak_text = probe_text
                pcm_basis = 'probe results.txt directly records PCM samples'
                decode_basis = 'seek-window decode; full-PCM equivalence not yet verified'
            else:
                cp, cr = read(gp.parent / 'ctc_probs.csv')
                anchor_record = _one(r'^CTC Anchor \(([^)]+)\):\s*\n  Frame: (\d+)\s*\n  Time: (\d+\.\d{3})s\s*\n  Probability: (\d+\.\d{6})\s*$',text,'CTC anchor')
                selected = anchor_record[0]
                if not any(has(f'{name} = char_data.get({selected!r})') for name in ('er_anchor','anchor_char')): _blocked('No generator selection evidence')
                original = _one(r"^  First '([^']+)':",text,'original target')
                if original != target_text: _invalid('Historical original target mismatch')
                source = _one(r'^Source: (.+)$',text,'source label')
                if source not in (recording.name,str(recording),source_audio): _invalid('Historical source label conflict')
                w = _one(r'^Diagnostic Window[^\n]*:\s*\n  (\d+\.\d{3}) ~ (\d+\.\d{3})s$',text,'diagnostic window')
                logged_n = None; logged_frames = None; logged_ms = None
                formula = has; formula_prefix = prefix; chars = v.get('TARGET_CHARS'); peak_text = text
                pcm_basis = 'generator rounded slice endpoints; checked against complete CSV lattice (not independently logged)'
                decode_basis = 'full decode then sample slice; actual PCM not available'
            if not isinstance(chars,list) or not chars or any(not isinstance(c,str) or len(c)!=1 for c in chars) or len(set(chars)) != len(chars): _blocked('Missing supported generator target declarations')
            if chars[0] != target_text or selected not in chars: _invalid('Target conflicts with generator declaration')
            if ctc_target_text is not None and ctc_target_text != selected: _invalid('Explicit CTC mapping conflict')
            audio_var = 'audio' if formula_prefix == 'WINDOW' else 'diagnostic_audio'
            if not all(formula(s) for s in ('num_frames = emission.shape[0]', f'frame_duration = len({audio_var}) / num_frames / 16000', f'frame_time = {formula_prefix}_START + frame_idx * frame_duration')): _blocked('Unsupported frame formula')
            if formula_prefix != 'WINDOW' and not all(formula(s) for s in ('full_audio = decode_full_audio(MP3_PATH)', 'start_sample_diag = round(DIAGNOSTIC_WINDOW_START * 16000)', 'end_sample_diag = round(DIAGNOSTIC_WINDOW_END * 16000)', 'diagnostic_audio = full_audio[start_sample_diag:end_sample_diag]')): _blocked('Unsupported PCM slice formula')
            if formula_prefix == 'WINDOW' and not formula('audio = decode_audio_window(MP3_PATH, WINDOW_START, WINDOW_END)'): _blocked('Unsupported seek-window formula')
            _rounded(start,w[0],3,'window start'); _rounded(end,w[1],3,'window end')
            n = round(end*16000)-round(start*16000)
            if n <= 0: _invalid('Empty PCM window')
            if logged_n is not None and logged_n != n: _invalid('Logged PCM count conflicts with window')
            groups, frames = _series(cr,chars)
            if logged_frames is not None and frames != int(logged_frames): _invalid('Logged CTC frame count conflict')
            dt = n / frames / 16000
            if logged_ms is not None: _rounded(dt*1000,logged_ms,3,'logged frame duration')
            for char, rows in groups.items():
                for frame,time,prob in rows:
                    if not start <= time < end or not math.isclose(time,start+frame*dt,rel_tol=0,abs_tol=1e-9): _invalid('CSV frame/time formula conflict')
                pk = _one(rf"^\s*Character '{re.escape(char)}':\s*\n\s*Peak frame: (\d+)\s*\n\s*Peak time: (\d+\.\d{{3}})s\s*\n\s*Peak probability: (\d+\.\d{{6}})\s*$",peak_text,f'{char} peak')
                idx = int(pk[0]); maximum = max(p for _,_,p in rows)
                if idx >= frames or rows[idx][2] != maximum: _invalid('Historical peak frame conflict')
                _rounded(rows[idx][1],pk[1],3,'peak time'); _rounded(rows[idx][2],pk[2],6,'peak probability')
            char, frame_text, txt_time, txt_prob = anchor_record
            frame = int(frame_text)
            if char != selected or frame >= frames: _invalid('Invalid selected frame')
            _, time, prob = groups[char][frame]
            if prob != max(p for _,_,p in groups[char]): _invalid('Selected frame conflicts with historical within-token peak rule')
            _rounded(time,txt_time,3,'selected time'); _rounded(prob,txt_prob,6,'selected probability')
            if secondary_json_path or secondary_generator_path:
                if not secondary_json_path or not secondary_generator_path: _blocked('Incomplete secondary evidence pair')
                sj, sr = read(secondary_json_path); sg, sgr = read(secondary_generator_path)
                if sj.parent != sg.parent: _blocked('Secondary evidence/generator directory mismatch')
                sv, rec2, s2, e2, _, _ = _script(sgr,sg)
                if (rec2,s2,e2) != (recording,start,end): _invalid('Secondary recording/window conflict')
                if not isinstance(sv.get('CTC_PROBS_CSV'),Path) or (sg.parent/sv['CTC_PROBS_CSV']).resolve() != cp: _invalid('Secondary CSV lineage conflict')
                data = _json(sr)
                if not isinstance(data,dict): _invalid('Invalid secondary JSON')
                a = data.get('ctc_anchor'); window = data.get('diagnostic_window')
                if not isinstance(a,dict) or not isinstance(window,dict): _blocked('Missing secondary anchor/window')
                if (_finite(window.get('start'),'secondary start'),_finite(window.get('end'),'secondary end')) != (start,end): _invalid('Secondary JSON window conflict')
                if a.get('char') != char or _integer(a.get('frame'),'secondary frame') != frame or sv.get('CTC_ANCHOR_CHAR') != char or _integer(sv.get('CTC_ANCHOR_FRAME'),'secondary script frame') != frame: _invalid('Secondary anchor conflict')
                _rounded(time,_finite(a.get('time'),'secondary time'),3,'secondary time')
                _rounded(time,_finite(sv.get('CTC_ANCHOR_TIME'),'secondary script time'),3,'secondary script time')
                if 'probability' in a: _rounded(prob,_finite(a['probability'],'secondary probability'),6,'secondary probability')
                if 'sample_rate' in data and _integer(data['sample_rate'],'secondary sample rate') != 16000: _invalid('Secondary sample rate conflict')
                if 'source' in data and data['source'] not in (recording.name,str(recording),source_audio): _invalid('Secondary source conflict')
            provenance = dict(validation_scope='historical_metadata_only', recording_path_basis='generator script directory assumed as historical cwd', historical_cwd_recorded=False, historical_audio_digest_verified=False, source_file_exists=recording.is_file(), decode_basis=decode_basis, diagnostic_samples=n, diagnostic_samples_basis=pcm_basis, ctc_frames=frames, ctc_frames_basis='complete contiguous CSV series for every declared character', frame_duration_seconds=dt, mapping_basis='original target declaration + explicit historical generator token selection', historical_txt_time=txt_time, historical_txt_time_precision_seconds=0.001, coordinate_basis='full precision CSV checked against generator formula', token_id=None, evidence_sha256={str(p):hashlib.sha256(b).hexdigest() for p,b in originals.items()})
            context = CoordinateContext(start,end,16000,dt,provenance['coordinate_basis'])
            normalized = dict(source=str(recording), sample_rate=16000, diagnostic_window=dict(start=start,end=end), target_text=target_text, ctc_target_text=char, char_alignments=[dict(char=char,frame=frame,time=time,probability=prob)], provenance=provenance)
            if self.output_dir is not None: self.output_dir.mkdir(parents=True,exist_ok=True)
            path = Path(tempfile.mkdtemp(prefix='round27a_single_',dir=self.output_dir)) / 'standardized_evidence.json'
            path.write_text(json.dumps(normalized,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
            loaded = self.loader.load_evidence_for_sample(dict(sample_id=sample_id,target_text=target_text,ctc_target_text=char,source_audio=source_audio,evidence_paths=[str(path)]))
            status = SingleCharAdapterStatus(loaded.status.status,loaded.status.reason,loaded.status.conflicts)
            anchors = loaded.anchors if status.status == 'OK' else []
            for anchor in anchors: anchor.evidence_sources = list(dict.fromkeys([*anchor.evidence_sources,*(str(p) for p in originals)]))
            return SingleCharEvidenceResult(sample_id,target_text,status,anchors,[str(p) for p in originals],char,dt,context,path,loaded,provenance)
        except EvidenceError as exc: return reject(exc.status,str(exc))
        except OSError as exc: return reject('BLOCKED',str(exc))
        except (ValueError,TypeError,KeyError,OverflowError,SyntaxError,csv.Error) as exc: return reject('INVALID',str(exc))
