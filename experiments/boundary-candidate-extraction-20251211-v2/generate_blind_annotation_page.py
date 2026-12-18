#!/usr/bin/env python3
"""Generate blind annotation HTML pages from existing annotation_output_v3 data.

Reads samples_manifest.json and reuses the 44 existing MP3 files.
Produces:
  - blind_annotation.html       (40 mixed blind samples, seed=42)
  - known_boundary_review.html  (4 known target boundary samples)

No re-sampling, no audio re-extraction, no ASR. Does not modify
generate_annotation_html.py, existing audio, or the manifest.
"""

import json
import random
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = SCRIPT_DIR / 'annotation_output_v3'
MANIFEST_PATH = OUTPUT_DIR / 'samples_manifest.json'
AUDIO_DIR = OUTPUT_DIR / 'audio'

BLIND_CATEGORIES = {
    'normal_blind',
    'numeric_label_control',
    'other_similar_boundary_control',
}
KNOWN_CATEGORY = 'known_target_boundary'
RANDOM_SEED = 42

STORAGE_KEY_BLIND = 'blind_annotation_v3'
STORAGE_KEY_KNOWN = 'known_boundary_review_v3'


def load_samples():
    with open(MANIFEST_PATH, 'r', encoding='utf-8') as f:
        manifest = json.load(f)

    blind = [e for e in manifest if e['category'] in BLIND_CATEGORIES]
    known = [e for e in manifest if e['category'] == KNOWN_CATEGORY]

    rng = random.Random(RANDOM_SEED)
    rng.shuffle(blind)

    for i, entry in enumerate(blind):
        entry['blind_index'] = i + 1

    for entry in blind + known:
        audio_path = OUTPUT_DIR / entry['audio_file']
        if not audio_path.exists():
            raise FileNotFoundError(f"Missing audio file: {audio_path}")

    return blind, known


def build_sample_data(blind, known):
    blind_payload = []
    for entry in blind:
        blind_payload.append({
            'blind_index': entry['blind_index'],
            'stable_id': entry['stable_id'],
            'recording': entry['recording'],
            'run_version': entry['run_version'],
            'input_sha256': entry['input_sha256'],
            'left_segment_position': entry['left_segment_position'],
            'right_segment_position': entry['right_segment_position'],
            'left_text': entry['left_text'],
            'right_text': entry['right_text'],
            'left_sentence_start': entry['left_sentence_start'],
            'left_sentence_end': entry['left_sentence_end'],
            'right_sentence_start': entry['right_sentence_start'],
            'right_sentence_end': entry['right_sentence_end'],
            'audio_start_seconds': entry['audio_start_seconds'],
            'audio_end_seconds': entry['audio_end_seconds'],
            'audio_file': entry['audio_file'],
        })

    known_payload = []
    for entry in known:
        known_payload.append({
            'stable_id': entry['stable_id'],
            'recording': entry['recording'],
            'run_version': entry['run_version'],
            'input_sha256': entry['input_sha256'],
            'left_segment_position': entry['left_segment_position'],
            'right_segment_position': entry['right_segment_position'],
            'left_text': entry['left_text'],
            'right_text': entry['right_text'],
            'left_sentence_start': entry['left_sentence_start'],
            'left_sentence_end': entry['left_sentence_end'],
            'right_sentence_start': entry['right_sentence_start'],
            'right_sentence_end': entry['right_sentence_end'],
            'audio_start_seconds': entry['audio_start_seconds'],
            'audio_end_seconds': entry['audio_end_seconds'],
            'audio_file': entry['audio_file'],
        })

    return blind_payload, known_payload


COMMON_CSS = """
* { box-sizing: border-box; }
body {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Hiragino Sans", "Yu Gothic", sans-serif;
    margin: 0;
    background: #f4f5f7;
    color: #222;
}
header {
    position: sticky;
    top: 0;
    z-index: 10;
    background: #fff;
    border-bottom: 1px solid #ddd;
    padding: 12px 20px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 12px;
}
header h1 { font-size: 18px; margin: 0; }
.progress-wrap { flex: 1; min-width: 160px; }
.progress-bar {
    height: 10px;
    background: #e0e0e0;
    border-radius: 5px;
    overflow: hidden;
}
.progress-fill { height: 100%; background: #4a90d9; width: 0%; transition: width 0.2s; }
.progress-text { font-size: 12px; color: #666; margin-top: 2px; }
button {
    padding: 6px 12px;
    border: 1px solid #bbb;
    border-radius: 4px;
    background: #fff;
    cursor: pointer;
    font-size: 13px;
}
button:hover { background: #eef; }
button.primary { background: #4a90d9; color: #fff; border-color: #4a90d9; }
nav.controls {
    padding: 10px 20px;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
}
.sample-indicator { font-weight: bold; }
select#jump-select { padding: 4px 8px; font-size: 13px; max-width: 420px; }
main { padding: 0 20px 40px; }
.sample-card {
    background: #fff;
    border: 1px solid #ddd;
    border-radius: 8px;
    padding: 20px;
    max-width: 900px;
    margin: 0 auto;
}
.sample-header {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    border-bottom: 1px solid #eee;
    padding-bottom: 8px;
    margin-bottom: 14px;
}
.sample-number { font-size: 16px; font-weight: bold; }
.sample-meta { font-size: 12px; color: #888; }
.text-block { margin-bottom: 10px; }
.text-label { font-size: 12px; color: #666; margin-bottom: 2px; }
.text-content {
    font-size: 17px;
    line-height: 1.6;
    padding: 8px 12px;
    border-radius: 4px;
}
.left-text { background: #eaf3ff; border-left: 3px solid #4a90d9; }
.right-text { background: #fdeeee; border-left: 3px solid #d96a6a; }
.time-range { font-size: 12px; color: #999; margin-top: 2px; }
audio { width: 100%; margin: 14px 0; }
.dim-section {
    border-top: 1px solid #eee;
    padding-top: 14px;
    margin-top: 14px;
}
.dim-title { font-weight: bold; margin-bottom: 8px; font-size: 14px; }
.radio-group { display: flex; gap: 18px; flex-wrap: wrap; }
.radio-group label {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 14px;
    cursor: pointer;
    padding: 6px 12px;
    border: 1px solid #ddd;
    border-radius: 20px;
    user-select: none;
}
.radio-group label.selected { background: #4a90d9; color: #fff; border-color: #4a90d9; }
.radio-group input { margin: 0; }
textarea.notes {
    width: 100%;
    min-height: 70px;
    margin-top: 6px;
    padding: 8px;
    font-size: 14px;
    border: 1px solid #ccc;
    border-radius: 4px;
    font-family: inherit;
}
.save-status { font-size: 12px; color: #4a8f4a; }
.unsaved-mark { color: #c00; font-size: 11px; margin-left: 6px; }
.correction-section {
    border-top: 1px solid #e0e0e0;
    padding-top: 14px;
    margin-top: 14px;
    display: none;
}
.correction-section.visible { display: block; }
.correction-section .dim-title { font-weight: bold; margin-bottom: 8px; font-size: 14px; color: #333; }
.correction-section .correction-hint { font-size: 12px; color: #888; margin-bottom: 8px; }
.correction-textarea {
    width: 100%;
    min-height: 60px;
    padding: 8px;
    font-size: 14px;
    border: 1px solid #ccc;
    border-radius: 4px;
    font-family: inherit;
    margin-bottom: 8px;
}
.correction-textarea:last-child { margin-bottom: 0; }
.correction-pair { display: flex; gap: 12px; }
.correction-pair > div { flex: 1; }
.correction-pair .text-label { font-size: 12px; color: #666; margin-bottom: 4px; }
.speaker-assignment-section {
    border-top: 1px solid #e0e0e0;
    padding-top: 14px;
    margin-top: 14px;
}
.sentence-speaker-row {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 10px;
    padding: 8px;
    background: #f9f9f9;
    border-radius: 4px;
}
.sentence-speaker-row .sentence-text {
    flex: 1;
    font-size: 14px;
    color: #333;
    min-width: 200px;
}
.speaker-radio-group {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
}
.speaker-radio-group label {
    display: flex;
    align-items: center;
    gap: 4px;
    font-size: 13px;
    cursor: pointer;
    padding: 4px 10px;
    border: 1px solid #ddd;
    border-radius: 16px;
    user-select: none;
}
.speaker-radio-group label.selected { background: #4a90d9; color: #fff; border-color: #4a90d9; }
.speaker-radio-group input { margin: 0; }
.has-internal-switch {
    margin-top: 6px;
    padding-left: 24px;
}
.has-internal-switch label {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    cursor: pointer;
}
.btn-add-speaker {
    padding: 4px 10px;
    font-size: 12px;
    border: 1px dashed #999;
    background: #fff;
    color: #666;
}
.error-type-section {
    border-top: 1px solid #e0e0e0;
    padding-top: 14px;
    margin-top: 14px;
}
.error-type-checkbox-group {
    display: flex;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 10px;
}
.error-type-checkbox-group label {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    cursor: pointer;
    padding: 4px 10px;
    border: 1px solid #ddd;
    border-radius: 16px;
    user-select: none;
}
.error-type-checkbox-group label.checked {
    background: #d9534f;
    color: #fff;
    border-color: #d9534f;
}
.error-type-checkbox-group input { margin: 0; }
.not-applicable-mark {
    color: #888;
    font-size: 12px;
    font-style: italic;
    margin-left: 8px;
}
.dim-disabled {
    opacity: 0.5;
    pointer-events: none;
}
footer {
    position: fixed;
    bottom: 0;
    left: 0;
    right: 0;
    background: #fff;
    border-top: 1px solid #ddd;
    padding: 8px 20px;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
}
.hidden-file-input { display: none; }
"""

COMMON_JS = """
const BOUNDARY_OPTIONS = [
    { value: 'merge', label: '合并 (merge)' },
    { value: 'keep', label: '保持切分 (keep)' },
    { value: 'move_boundary', label: '移动断句 (move_boundary)' },
    { value: 'resegment', label: '重新划分 (resegment)' },
    { value: 'uncertain', label: '不确定 (uncertain)' },
];
const SPEAKER_OPTIONS = [
    { value: 'same_speaker', label: '同一说话人 (same)' },
    { value: 'different_speaker', label: '不同说话人 (different)' },
    { value: 'uncertain', label: '不确定 (uncertain)' },
];

const ERROR_TYPE_OPTIONS = [
    { value: 'duplicate_text', label: '文本重复 (duplicate_text)' },
    { value: 'missing_text', label: '文本缺失 (missing_text)' },
    { value: 'transcription_error', label: '文本识别错误 (transcription_error)' },
    { value: 'alignment_error', label: '时间对齐错误 (alignment_error)' },
    { value: 'other', label: '其他异常 (other)' },
];

const SAMPLE_STATUS_OPTIONS = [
    { value: 'valid', label: '正常样本 (valid)' },
    { value: 'invalid', label: '存在异常 (invalid)' },
    { value: 'uncertain', label: '不确定 (uncertain)' },
];

const SENTENCE_SPEAKER_IDS = ['A', 'B', 'C', 'D'];
const SENTENCE_SPEAKER_OPTIONS = SENTENCE_SPEAKER_IDS.map(id => ({ value: id, label: id }));
const UNCERTAIN_OPTION = { value: 'uncertain', label: '不确定' };
const NOT_APPLICABLE_OPTION = { value: 'not_applicable', label: '不适用 (not_applicable)' };

function escHtml(str) {
    return str ? String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;') : '';
}

function fmtTime(sec) {
    if (sec == null) return 'N/A';
    const m = Math.floor(sec / 60);
    const s = (sec % 60).toFixed(2);
    return m + ':' + (parseFloat(s) < 10 ? '0' : '') + s;
}

class AnnotationApp {
    constructor(samples, storageKey) {
        this.samples = samples;
        this.storageKey = storageKey;
        this.state = this.loadState();
        this.currentIndex = 0;
        this.saveOk = null;
        this.saveErrorMsg = '';
    }

    loadState() {
        try {
            const raw = localStorage.getItem(this.storageKey);
            if (raw) {
                const parsed = JSON.parse(raw);
                const state = {};
                for (const s of this.samples) {
                    const saved = parsed[s.stable_id] || {};
                    state[s.stable_id] = {
                        sample_status: saved.sample_status ?? null,
                        error_types: saved.error_types ?? null,
                        corrected_text: saved.corrected_text ?? null,
                        boundary_decision: saved.boundary_decision ?? null,
                        speaker_decision: saved.speaker_decision ?? null,
                        notes: saved.notes ?? '',
                        corrected_left_text: saved.corrected_left_text ?? null,
                        corrected_right_text: saved.corrected_right_text ?? null,
                        corrected_sentences: saved.corrected_sentences ?? null,
                        corrected_speaker_assignments: saved.corrected_speaker_assignments ?? null,
                    };
                }
                return state;
            }
        } catch (e) {
            console.warn('Failed to load saved state:', e);
        }
        const state = {};
        for (const s of this.samples) {
            state[s.stable_id] = {
                sample_status: null,
                error_types: null,
                corrected_text: null,
                boundary_decision: null,
                speaker_decision: null,
                notes: '',
                corrected_left_text: null,
                corrected_right_text: null,
                corrected_sentences: null,
                corrected_speaker_assignments: null,
            };
        }
        return state;
    }

    saveState() {
        try {
            localStorage.setItem(this.storageKey, JSON.stringify(this.state));
            this.saveOk = true;
            this.saveErrorMsg = '';
        } catch (e) {
            this.saveOk = false;
            this.saveErrorMsg = e.message || String(e);
            console.error('Failed to save state:', e);
        }
    }

    currentSample() {
        return this.samples[this.currentIndex];
    }

    getSpeakerAssignments(sid) {
        const st = this.state[sid];
        const boundary = st.boundary_decision;
        if (boundary !== 'move_boundary' && boundary !== 'resegment') {
            return null;
        }
        
        let sentences = [];
        if (boundary === 'move_boundary') {
            const left = st.corrected_left_text || this.state[sid].corrected_left_text || '';
            const right = st.corrected_right_text || '';
            if (left) sentences.push(left);
            if (right) sentences.push(right);
        } else if (boundary === 'resegment' && st.corrected_sentences) {
            sentences = st.corrected_sentences.filter(s => s.trim());
        }
        
        if (sentences.length === 0) return null;
        
        let assignments = st.corrected_speaker_assignments;
        if (!Array.isArray(assignments)) {
            assignments = sentences.map((_, idx) => ({
                sentence_index: idx,
                speaker_id: null,
                has_internal_switch: false
            }));
        }
        
        if (assignments.length !== sentences.length) {
            assignments = sentences.map((_, idx) => assignments[idx] || {
                sentence_index: idx,
                speaker_id: null,
                has_internal_switch: false
            });
        }
        
        assignments = assignments.map((a, idx) => ({
            sentence_index: idx,
            speaker_id: a.speaker_id || null,
            has_internal_switch: a.has_internal_switch || false
        }));
        
        return { sentences, assignments };
    }

    renderSpeakerAssignmentArea() {
        const s = this.currentSample();
        const container = document.getElementById('speaker-assignment-container');
        if (!container) return;
        
        const speakerData = this.getSpeakerAssignments(s.stable_id);
        if (!speakerData) {
            container.innerHTML = '';
            return;
        }
        
        const rows = speakerData.sentences.map((sent, idx) => {
            const assign = speakerData.assignments[idx] || { speaker_id: null, has_internal_switch: false };
            const radios = SENTENCE_SPEAKER_OPTIONS.concat([UNCERTAIN_OPTION]).map(opt => {
                const checked = assign.speaker_id === opt.value;
                return '<label class="' + (checked ? 'selected' : '') + '">' +
                    '<input type="radio" name="speaker_assign_' + idx + '_' + s.stable_id + '" value="' + opt.value + '"' +
                    (checked ? ' checked' : '') + '>' + opt.label + '</label>';
            }).join('');
            
            const switchChecked = assign.has_internal_switch ? ' checked' : '';
            
            return '<div class="sentence-speaker-row">' +
                '<div class="sentence-text">' + escHtml(sent) + '</div>' +
                '<div class="speaker-radio-group">' + radios + '</div>' +
                '<div class="has-internal-switch">' +
                    '<label><input type="checkbox" class="internal-switch-check" data-index="' + idx + '"' + switchChecked + '> 句内有切换</label>' +
                '</div>' +
            '</div>';
        }).join('');
        
        container.innerHTML = '<div class="speaker-assignment-section">' +
            '<div class="dim-title">修正后句子说话人归属</div>' +
            '<div class="correction-hint">为每个修正后的句子选择说话人（A/B/C/D或不确定）。如句子内部仍有说话人切换，请勾选"句内有切换"。说话人ID仅在当前样本内有效。</div>' +
            rows +
        '</div>';
        
        const speakerRadios = container.querySelectorAll('[name^="speaker_assign_"]');
        speakerRadios.forEach(radio => {
            radio.addEventListener('change', (e) => {
                const match = e.target.name.match(/speaker_assign_([0-9]+)_/);
                if (!match) return;
                const idx = parseInt(match[1], 10);
                const sid = this.currentSample().stable_id;
                const st = this.state[sid];
                if (!Array.isArray(st.corrected_speaker_assignments)) {
                    st.corrected_speaker_assignments = [];
                }
                while (st.corrected_speaker_assignments.length <= idx) {
                    st.corrected_speaker_assignments.push({ sentence_index: st.corrected_speaker_assignments.length, speaker_id: null, has_internal_switch: false });
                }
                st.corrected_speaker_assignments[idx].speaker_id = e.target.value;
                this.onStateChange();
            });
        });

        const switchChecks = container.querySelectorAll('.internal-switch-check');
        switchChecks.forEach(check => {
            check.addEventListener('change', (e) => {
                const idx = parseInt(e.target.dataset.index, 10);
                const sid = this.currentSample().stable_id;
                const st = this.state[sid];
                if (!Array.isArray(st.corrected_speaker_assignments)) {
                    st.corrected_speaker_assignments = [];
                }
                while (st.corrected_speaker_assignments.length <= idx) {
                    st.corrected_speaker_assignments.push({ sentence_index: st.corrected_speaker_assignments.length, speaker_id: null, has_internal_switch: false });
                }
                st.corrected_speaker_assignments[idx].has_internal_switch = e.target.checked;
                this.onStateChange();
            });
        });
    }

    isComplete(sid) {
        const st = this.state[sid];
        
        if (st.sample_status === null) {
            return false;
        }
        
        if (st.sample_status === 'invalid') {
            if (!st.error_types || st.error_types.length === 0) {
                return false;
            }
        }
        
        if (st.boundary_decision === null) {
            return false;
        }
        
        if (st.speaker_decision === null) {
            return false;
        }
        
        if (st.boundary_decision === 'move_boundary' || st.boundary_decision === 'resegment') {
            const speakerData = this.getSpeakerAssignments(sid);
            if (!speakerData || !speakerData.assignments) {
                return false;
            }
            for (const assign of speakerData.assignments) {
                if (!assign.speaker_id) {
                    return false;
                }
            }
        }
        
        return true;
    }

    progress() {
        let done = 0;
        for (const s of this.samples) {
            if (this.isComplete(s.stable_id)) done++;
        }
        return { done, total: this.samples.length };
    }

    render() {
        const s = this.currentSample();
        const st = this.state[s.stable_id];
        const isBlind = s.blind_index != null;
        const numberLabel = isBlind
            ? '样本 ' + s.blind_index + ' / ' + this.samples.length
            : '验证样本';

        const sampleStatusRadio = SAMPLE_STATUS_OPTIONS.map(o => {
            const checked = st.sample_status === o.value;
            return '<label class="' + (checked ? 'selected' : '') + '">' +
                '<input type="radio" name="sample_status_' + s.stable_id + '" value="' + o.value + '"' +
                (checked ? ' checked' : '') + '>' + o.label + '</label>';
        }).join('');

        const errorTypeChecks = ERROR_TYPE_OPTIONS.map(opt => {
            const checked = st.error_types && st.error_types.includes(opt.value);
            return '<label class="' + (checked ? 'checked' : '') + '">' +
                '<input type="checkbox" class="error-type-check" data-value="' + opt.value + '"' +
                (checked ? ' checked' : '') + '>' + opt.label + '</label>';
        }).join('');

        const boundaryRadio = BOUNDARY_OPTIONS.concat([NOT_APPLICABLE_OPTION]).map(o => {
            const checked = st.boundary_decision === o.value;
            return '<label class="' + (checked ? 'selected' : '') + '">' +
                '<input type="radio" name="boundary_' + s.stable_id + '" value="' + o.value + '"' +
                (checked ? ' checked' : '') + '>' + o.label + '</label>';
        }).join('');

        const speakerRadio = SPEAKER_OPTIONS.concat([NOT_APPLICABLE_OPTION]).map(o => {
            const checked = st.speaker_decision === o.value;
            return '<label class="' + (checked ? 'selected' : '') + '">' +
                '<input type="radio" name="speaker_' + s.stable_id + '" value="' + o.value + '"' +
                (checked ? ' checked' : '') + '>' + o.label + '</label>';
        }).join('');

        const notesVal = st.notes ? escHtml(st.notes) : '';
        const correctedTextVal = st.corrected_text ? escHtml(st.corrected_text) : '';

        const clVal = st.corrected_left_text != null ? escHtml(st.corrected_left_text) : escHtml(s.left_text);
        const crVal = st.corrected_right_text != null ? escHtml(st.corrected_right_text) : escHtml(s.right_text);
        const csVal = st.corrected_sentences != null ? escHtml(st.corrected_sentences.join(String.fromCharCode(10))) : escHtml(s.left_text + String.fromCharCode(10) + s.right_text);
        const moveVisible = st.boundary_decision === 'move_boundary' ? ' visible' : '';
        const resegVisible = st.boundary_decision === 'resegment' ? ' visible' : '';
        const errorTypeVisible = st.sample_status === 'invalid' ? ' visible' : '';
        const correctedTextVisible = (st.sample_status === 'invalid' && st.error_types && st.error_types.some(t => 
            t === 'duplicate_text' || t === 'missing_text' || t === 'transcription_error'
        )) ? ' visible' : '';

        document.getElementById('sample-card').innerHTML =
            '<div class="sample-header">' +
                '<span class="sample-number">' + numberLabel + '</span>' +
                '<span class="sample-meta">' + s.recording + '</span>' +
            '</div>' +
            '<div class="text-block">' +
                '<div class="text-label">左句（原始）</div>' +
                '<div class="text-content left-text">' + s.left_text + '</div>' +
                '<div class="time-range">时间: ' + fmtTime(s.left_sentence_start) + ' - ' + fmtTime(s.left_sentence_end) + '</div>' +
            '</div>' +
            '<div class="text-block">' +
                '<div class="text-label">右句（原始）</div>' +
                '<div class="text-content right-text">' + s.right_text + '</div>' +
                '<div class="time-range">时间: ' + fmtTime(s.right_sentence_start) + ' - ' + fmtTime(s.right_sentence_end) + '</div>' +
            '</div>' +
            '<div class="time-range">原始音频范围: ' + fmtTime(s.audio_start_seconds) + ' - ' + fmtTime(s.audio_end_seconds) + '</div>' +
            '<audio controls preload="metadata"><source src="' + s.audio_file + '" type="audio/mpeg">您的浏览器不支持音频播放。</audio>' +
            '<div class="dim-section">' +
                '<div class="dim-title">维度零：样本有效性判断</div>' +
                '<div class="radio-group" id="sample-status-group">' + sampleStatusRadio + '</div>' +
            '</div>' +
            '<div class="error-type-section' + errorTypeVisible + '" id="error-type-container">' +
                '<div class="dim-title">异常类型（至少选择一种）</div>' +
                '<div class="correction-hint">选择存在异常后，请勾选具体的异常类型。可同时选择多个类型。</div>' +
                '<div class="error-type-checkbox-group" id="error-type-group">' + errorTypeChecks + '</div>' +
            '</div>' +
            '<div class="correction-section' + correctedTextVisible + '" id="corrected-text-section">' +
                '<div class="dim-title">修正后文本（可选）</div>' +
                '<div class="correction-hint">如能确定正确文本，请在此提供。此文本不会覆盖原始数据，仅用于记录人工判断。</div>' +
                '<textarea class="correction-textarea" id="corrected-text" placeholder="修正后的完整文本（如无法确定可留空）...">' + correctedTextVal + '</textarea>' +
            '</div>' +
            '<div class="dim-section">' +
                '<div class="dim-title">维度一：边界判断（此处是否应该合并？）</div>' +
                '<div class="radio-group" id="boundary-group">' + boundaryRadio + '</div>' +
            '</div>' +
            '<div class="correction-section' + moveVisible + '" id="move-boundary-section">' +
                '<div class="dim-title">修正断句位置</div>' +
                '<div class="correction-hint">修改左右句文本，代表人工判断的正确断句。文本仅代表标注，不自动推算时间戳。</div>' +
                '<div class="correction-pair">' +
                    '<div><div class="text-label">修正后左句</div><textarea class="correction-textarea" id="corrected-left">' + clVal + '</textarea></div>' +
                    '<div><div class="text-label">修正后右句</div><textarea class="correction-textarea" id="corrected-right">' + crVal + '</textarea></div>' +
                '</div>' +
            '</div>' +
            '<div class="correction-section' + resegVisible + '" id="resegment-section">' +
                '<div class="dim-title">重新划分句子</div>' +
                '<div class="correction-hint">每行代表一个修正后的句子。文本仅代表标注，不自动推算时间戳。</div>' +
                '<textarea class="correction-textarea" id="corrected-sentences" style="min-height:100px;" placeholder="每行一个句子...">' + csVal + '</textarea>' +
            '</div>' +
            '<div id="speaker-assignment-container"></div>' +
            '<div class="dim-section">' +
                '<div class="dim-title">维度二：说话人判断（边界两侧是否同一说话人？）</div>' +
                '<div class="correction-hint">说话人判断针对原始边界两侧紧邻的发声片段，与上方修正无关。</div>' +
                '<div class="radio-group" id="speaker-group">' + speakerRadio + '</div>' +
            '</div>' +
            '<div class="dim-section">' +
                '<div class="dim-title">备注（可选）</div>' +
                '<textarea class="notes" id="notes-field" placeholder="如有特殊观察请记录...">' + notesVal + '</textarea>' +
            '</div>';

        document.getElementById('sample-indicator').textContent = numberLabel;

        this.renderSpeakerAssignmentArea();

        const sampleStatusInputs = document.querySelectorAll('#sample-status-group input');
        sampleStatusInputs.forEach(inp => {
            inp.addEventListener('change', (e) => {
                const sid = this.currentSample().stable_id;
                const st = this.state[sid];
                st.sample_status = e.target.value;
                
                if (st.sample_status !== 'invalid') {
                    st.error_types = null;
                }
                
                this.onStateChange();
                this.render();
            });
        });

        const errorTypeInputs = document.querySelectorAll('.error-type-check');
        errorTypeInputs.forEach(inp => {
            inp.addEventListener('change', (e) => {
                const sid = this.currentSample().stable_id;
                const st = this.state[sid];
                const errorType = e.target.dataset.value;
                const checked = e.target.checked;
                
                if (!Array.isArray(st.error_types)) {
                    st.error_types = [];
                }
                
                if (checked && !st.error_types.includes(errorType)) {
                    st.error_types.push(errorType);
                } else if (!checked) {
                    st.error_types = st.error_types.filter(t => t !== errorType);
                }
                
                if (st.error_types.length === 0) {
                    st.error_types = null;
                }
                
                this.onStateChange();
                this.render();
            });
        });

        const correctedTextField = document.getElementById('corrected-text');
        if (correctedTextField) correctedTextField.addEventListener('input', (e) => {
            this.state[this.currentSample().stable_id].corrected_text = e.target.value;
            this.onStateChange();
        });

        const boundaryInputs = document.querySelectorAll('#boundary-group input');
        boundaryInputs.forEach(inp => {
            inp.addEventListener('change', () => {
                const prevDecision = this.state[s.stable_id].boundary_decision;
                const newDecision = inp.value;
                this.state[s.stable_id].boundary_decision = newDecision;
                
                // Clear speaker assignments when switching between move_boundary and resegment
                // or when switching to/from a decision that requires speaker assignments
                const needsAssignments = (newDecision === 'move_boundary' || newDecision === 'resegment');
                const prevNeedsAssignments = (prevDecision === 'move_boundary' || prevDecision === 'resegment');
                
                if (needsAssignments !== prevNeedsAssignments || 
                    (needsAssignments && prevNeedsAssignments && newDecision !== prevDecision)) {
                    this.state[s.stable_id].corrected_speaker_assignments = null;
                }
                
                this.onStateChange();
                this.toggleCorrectionSections();
                this.renderSpeakerAssignmentArea();
            });
        });
        const speakerInputs = document.querySelectorAll('#speaker-group input');
        speakerInputs.forEach(inp => {
            inp.addEventListener('change', () => {
                this.state[s.stable_id].speaker_decision = inp.value;
                this.onStateChange();
            });
        });
        document.getElementById('notes-field').addEventListener('input', (e) => {
            this.state[s.stable_id].notes = e.target.value;
            this.onStateChange();
        });

        const clField = document.getElementById('corrected-left');
        if (clField) clField.addEventListener('input', (e) => {
            this.state[s.stable_id].corrected_left_text = e.target.value;
            this.state[s.stable_id].corrected_speaker_assignments = null;
            this.onStateChange();
            this.renderSpeakerAssignmentArea();
        });
        const crField = document.getElementById('corrected-right');
        if (crField) crField.addEventListener('input', (e) => {
            this.state[s.stable_id].corrected_right_text = e.target.value;
            this.state[s.stable_id].corrected_speaker_assignments = null;
            this.onStateChange();
            this.renderSpeakerAssignmentArea();
        });
        const csField = document.getElementById('corrected-sentences');
        if (csField) csField.addEventListener('input', (e) => {
            this.state[s.stable_id].corrected_sentences = e.target.value.split(String.fromCharCode(10));
            this.state[s.stable_id].corrected_speaker_assignments = null;
            this.onStateChange();
            this.renderSpeakerAssignmentArea();
        });

        this.renderProgress();
        this.renderJumpSelect();
    }

    toggleCorrectionSections() {
        const st = this.state[this.currentSample().stable_id];
        const moveSec = document.getElementById('move-boundary-section');
        const resegSec = document.getElementById('resegment-section');
        if (moveSec) moveSec.classList.toggle('visible', st.boundary_decision === 'move_boundary');
        if (resegSec) resegSec.classList.toggle('visible', st.boundary_decision === 'resegment');
    }

    onStateChange() {
        this.saveState();
        this.renderProgress();
        this.updateSelectionStyles();
        this.renderJumpSelect();
    }

    updateSelectionStyles() {
        const s = this.currentSample();
        const st = this.state[s.stable_id];
        document.querySelectorAll('#boundary-group label').forEach(lbl => {
            const inp = lbl.querySelector('input');
            lbl.classList.toggle('selected', inp.value === st.boundary_decision);
        });
        document.querySelectorAll('#speaker-group label').forEach(lbl => {
            const inp = lbl.querySelector('input');
            lbl.classList.toggle('selected', inp.value === st.speaker_decision);
        });
        const unsavedEl = document.querySelector('.unsaved-mark');
        if (unsavedEl) unsavedEl.remove();
    }

    renderProgress() {
        const p = this.progress();
        const pct = p.total > 0 ? (p.done / p.total * 100) : 0;
        document.getElementById('progress-fill').style.width = pct + '%';
        const progressText = '已完成 ' + p.done + ' / ' + p.total;
        document.getElementById('progress-text').textContent = progressText;

        const statusEl = document.getElementById('save-status');
        if (statusEl) {
            if (this.saveOk === false) {
                statusEl.textContent = '⚠ 自动保存失败（' + (this.saveErrorMsg || '未知错误') + '），请立即导出JSON备份！';
                statusEl.style.color = '#c00';
                statusEl.style.fontWeight = 'bold';
            } else if (this.saveOk === true) {
                statusEl.textContent = '✓ 已保存';
                statusEl.style.color = '#4a8f4a';
                statusEl.style.fontWeight = 'normal';
            } else {
                statusEl.textContent = '';
            }
        }
    }

    renderJumpSelect() {
        const sel = document.getElementById('jump-select');
        const prev = sel.value;
        sel.innerHTML = this.samples.map((s, i) => {
            const st = this.state[s.stable_id];
            const mark = this.isComplete(s.stable_id) ? '✓' : '○';
            const label = s.blind_index != null ? ('#' + s.blind_index) : s.stable_id.slice(0, 30);
            const b = st.boundary_decision || '—';
            const sp = st.speaker_decision || '—';
            return '<option value="' + i + '">' + mark + ' ' + label + '  边界:' + b + '  说话人:' + sp + '</option>';
        }).join('');
        sel.value = prev !== '' ? prev : String(this.currentIndex);
    }

    goto(index) {
        if (index < 0 || index >= this.samples.length) return;
        this.currentIndex = index;
        this.render();
        window.scrollTo(0, 0);
    }

    next() { this.goto(this.currentIndex + 1); }
    prev() { this.goto(this.currentIndex - 1); }

    gotoNextIncomplete() {
        for (let i = 0; i < this.samples.length; i++) {
            const idx = (this.currentIndex + 1 + i) % this.samples.length;
            if (!this.isComplete(this.samples[idx].stable_id)) {
                this.goto(idx);
                return;
            }
        }
        alert('所有样本的必填维度均已完成。');
    }

    exportJSON() {
        this.saveState();
        const result = this.samples.map(s => {
            const st = this.state[s.stable_id];
            
            // Boundary evaluation: include merge/keep, or move_boundary/resegment with valid corrected text
            const boundaryWhitelist = ['merge', 'keep', 'move_boundary', 'resegment'];
            let excludeFromBoundary = true;
            
            if (boundaryWhitelist.includes(st.boundary_decision)) {
                if (st.boundary_decision === 'move_boundary') {
                    const leftText = (st.corrected_left_text || '').trim();
                    const rightText = (st.corrected_right_text || '').trim();
                    excludeFromBoundary = !(leftText && rightText);
                } else if (st.boundary_decision === 'resegment') {
                    const sentences = st.corrected_sentences || [];
                    excludeFromBoundary = !(Array.isArray(sentences) && sentences.length > 0 && 
                        sentences.some(s => s && s.trim()));
                } else {
                    excludeFromBoundary = false;
                }
            }
            
            // Speaker evaluation: include same_speaker/different_speaker
            const speakerWhitelist = ['same_speaker', 'different_speaker'];
            const excludeFromSpeaker = !speakerWhitelist.includes(st.speaker_decision);
            
            return {
                stable_id: s.stable_id,
                recording: s.recording,
                run_version: s.run_version,
                input_sha256: s.input_sha256,
                left_segment_position: s.left_segment_position,
                right_segment_position: s.right_segment_position,
                sample_status: st.sample_status,
                error_types: st.error_types,
                corrected_text: st.corrected_text,
                boundary_decision: st.boundary_decision,
                speaker_decision: st.speaker_decision,
                exclude_from_boundary_evaluation: excludeFromBoundary,
                exclude_from_speaker_evaluation: excludeFromSpeaker,
                notes: st.notes,
                corrected_left_text: st.corrected_left_text,
                corrected_right_text: st.corrected_right_text,
                corrected_sentences: st.corrected_sentences,
                corrected_speaker_assignments: st.corrected_speaker_assignments,
            };
        });
        const blob = new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = this.storageKey + '_export.json';
        a.click();
        URL.revokeObjectURL(url);
    }

    importJSON(file) {
        const reader = new FileReader();
        reader.onload = (e) => {
            try {
                const data = JSON.parse(e.target.result);
                if (!Array.isArray(data)) throw new Error('格式错误：应为数组');
                let imported = 0;
                for (const item of data) {
                    const sid = item.stable_id;
                    if (sid && this.state[sid]) {
                        this.state[sid].sample_status = item.sample_status ?? null;
                        this.state[sid].error_types = item.error_types ?? null;
                        this.state[sid].corrected_text = item.corrected_text ?? null;
                        this.state[sid].boundary_decision = item.boundary_decision ?? null;
                        this.state[sid].speaker_decision = item.speaker_decision ?? null;
                        this.state[sid].notes = item.notes ?? '';
                        this.state[sid].corrected_left_text = item.corrected_left_text ?? null;
                        this.state[sid].corrected_right_text = item.corrected_right_text ?? null;
                        this.state[sid].corrected_sentences = item.corrected_sentences ?? null;
                        this.state[sid].corrected_speaker_assignments = item.corrected_speaker_assignments ?? null;
                        imported++;
                    }
                }
                this.saveState();
                this.render();
                alert('成功导入 ' + imported + ' 条记录。');
            } catch (err) {
                alert('导入失败：' + err.message);
            }
        };
        reader.readAsText(file);
    }
}

function setupApp(app) {
    document.getElementById('btn-prev').addEventListener('click', () => app.prev());
    document.getElementById('btn-next').addEventListener('click', () => app.next());
    document.getElementById('btn-incomplete').addEventListener('click', () => app.gotoNextIncomplete());
    document.getElementById('btn-export').addEventListener('click', () => app.exportJSON());
    document.getElementById('jump-select').addEventListener('change', (e) => {
        app.goto(parseInt(e.target.value, 10));
    });
    const fileInput = document.getElementById('import-file');
    document.getElementById('btn-import').addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', (e) => {
        if (e.target.files.length > 0) {
            app.importJSON(e.target.files[0]);
            e.target.value = '';
        }
    });
    app.render();
}
"""


def generate_blind_page(blind_payload):
    data_json = json.dumps(blind_payload, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>边界断句盲听标注</title>
<style>{COMMON_CSS}</style>
</head>
<body>
<header>
    <h1>边界断句盲听标注（40条）</h1>
    <div class="progress-wrap">
        <div class="progress-bar"><div class="progress-fill" id="progress-fill"></div></div>
        <div class="progress-text" id="progress-text"></div>
    </div>
    <span class="save-status" id="save-status"></span>
</header>
<nav class="controls">
    <button id="btn-prev">← 上一条</button>
    <button id="btn-next">下一条 →</button>
    <button id="btn-incomplete">跳到未完成</button>
    <select id="jump-select"></select>
    <span class="sample-indicator" id="sample-indicator"></span>
</nav>
<main>
    <div class="sample-card" id="sample-card"></div>
</main>
<footer>
    <button class="primary" id="btn-export">导出 JSON</button>
    <button id="btn-import">导入 JSON 备份</button>
    <input type="file" id="import-file" class="hidden-file-input" accept=".json">
    <span style="font-size:12px;color:#888;">进度自动保存至浏览器 localStorage，刷新不丢失。</span>
</footer>
<script>
{COMMON_JS}
</script>
<script>
const SAMPLES = {data_json};
const app = new AnnotationApp(SAMPLES, '{STORAGE_KEY_BLIND}');
setupApp(app);
</script>
</body>
</html>
"""


def generate_known_page(known_payload):
    data_json = json.dumps(known_payload, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>已知目标边界验证</title>
<style>{COMMON_CSS}</style>
</head>
<body>
<header>
    <h1>已知目标边界验证（4条）</h1>
    <div class="progress-wrap">
        <div class="progress-bar"><div class="progress-fill" id="progress-fill"></div></div>
        <div class="progress-text" id="progress-text"></div>
    </div>
</header>
<nav class="controls">
    <button id="btn-prev">← 上一条</button>
    <button id="btn-next">下一条 →</button>
    <button id="btn-incomplete">跳到未完成</button>
    <select id="jump-select"></select>
    <span class="sample-indicator" id="sample-indicator"></span>
</nav>
<main>
    <div class="sample-card" id="sample-card"></div>
</main>
<footer>
    <button class="primary" id="btn-export">导出 JSON</button>
    <button id="btn-import">导入 JSON 备份</button>
    <input type="file" id="import-file" class="hidden-file-input" accept=".json">
    <span style="font-size:12px;color:#888;">验证页面独立保存，不与盲听页面混淆。</span>
</footer>
<script>
{COMMON_JS}
</script>
<script>
const SAMPLES = {data_json};
const app = new AnnotationApp(SAMPLES, '{STORAGE_KEY_KNOWN}');
setupApp(app);
</script>
</body>
</html>
"""


def main():
    print('=== Generating Blind Annotation Pages ===\n')

    blind, known = load_samples()
    print(f'Blind samples: {len(blind)}')
    print(f'Known boundary samples: {len(known)}')

    blind_payload, known_payload = build_sample_data(blind, known)

    blind_html = generate_blind_page(blind_payload)
    blind_path = OUTPUT_DIR / 'blind_annotation.html'
    with open(blind_path, 'w', encoding='utf-8') as f:
        f.write(blind_html)
    print(f'\nGenerated: {blind_path}')

    known_html = generate_known_page(known_payload)
    known_path = OUTPUT_DIR / 'known_boundary_review.html'
    with open(known_path, 'w', encoding='utf-8') as f:
        f.write(known_html)
    print(f'Generated: {known_path}')

    print('\n=== Verification ===')
    manifest_stable_ids = set()
    with open(MANIFEST_PATH, 'r', encoding='utf-8') as f:
        for entry in json.load(f):
            manifest_stable_ids.add(entry['stable_id'])

    blind_ids = [e['stable_id'] for e in blind_payload]
    known_ids = [e['stable_id'] for e in known_payload]

    assert len(blind_payload) == 40, f'Expected 40 blind samples, got {len(blind_payload)}'
    assert len(known_payload) == 4, f'Expected 4 known samples, got {len(known_payload)}'
    assert len(set(blind_ids)) == 40, 'Duplicate stable_ids in blind set'
    assert set(blind_ids).isdisjoint(known_ids), 'Overlap between blind and known sets'
    assert set(blind_ids) | set(known_ids) == manifest_stable_ids, 'stable_id mismatch vs manifest'

    for entry in blind_payload + known_payload:
        audio_path = OUTPUT_DIR / entry['audio_file']
        assert audio_path.exists(), f'Missing audio: {audio_path}'
        assert entry['audio_file'].startswith('audio/'), 'Audio path must be relative'

    print(f'  ✓ 40 blind samples, 4 known samples')
    print(f'  ✓ stable_ids match manifest 1:1, no overlap')
    print(f'  ✓ All audio relative paths valid')
    print(f'  ✓ Blind order shuffled with seed {RANDOM_SEED}')

    print('\n=== Done ===')


if __name__ == '__main__':
    main()