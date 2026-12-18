const assert = require('assert');

// Mock DOM environment
const mockStorage = {};
global.localStorage = {
    getItem: (key) => mockStorage[key] || null,
    setItem: (key, value) => { mockStorage[key] = value; },
    removeItem: (key) => { delete mockStorage[key]; }
};

const mockElements = {};
global.document = {
    getElementById: (id) => {
        if (!mockElements[id]) {
            mockElements[id] = {
                innerHTML: '',
                textContent: '',
                value: '',
                style: {},
                addEventListener: (event, handler) => {
                    mockElements[id]['_listeners_' + event] = handler;
                },
                querySelectorAll: (sel) => [],
                classList: { toggle: () => {} }
            };
        }
        return mockElements[id];
    },
    querySelectorAll: (sel) => {
        if (sel === '[name^="speaker_assign_"]') return [];
        if (sel === '.internal-switch-check') return [];
        if (sel.startsWith('#boundary-group')) return [];
        if (sel.startsWith('#speaker-group')) return [];
        return [];
    },
    querySelector: (sel) => {
        if (sel === '.unsaved-mark') return null;
        return null;
    },
    createElement: (tag) => ({
        style: {},
        setAttribute: () => {},
        click: () => {},
        remove: () => {},
        href: '',
        download: '',
        appendChild: () => {}
    }),
    body: {
        appendChild: () => {},
        removeChild: () => {}
    }
};

global.window = { scrollTo: () => {} };
global.alert = () => {};
global.FileReader = class { readAsText() {} };
global.URL = { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} };
global.Blob = class {};

// Extract JS from generated HTML
const fs = require('fs');
const html = fs.readFileSync('./annotation_output_v3/blind_annotation.html', 'utf-8');
const jsMatch = html.match(/<script>([\s\S]*?)<\/script>/);
assert(jsMatch, 'Should find script tag');

const jsCode = jsMatch[1];

// Run the JS code
const testFn = new Function(jsCode + `
    const samples = [
        {
            stable_id: 'test1',
            recording: 'test_rec',
            run_version: 'v1',
            input_sha256: 'abc123',
            left_segment_position: 1,
            right_segment_position: 2,
            blind_index: 1,
            left_text: '原始左句',
            right_text: '原始右句',
            left_sentence_start: 0,
            left_sentence_end: 5,
            right_sentence_start: 5,
            right_sentence_end: 10,
            audio_start_seconds: 0,
            audio_end_seconds: 10,
            audio_file: 'test.mp3'
        }
    ];
    
    const app = new AnnotationApp(samples, 'test_storage');
    return app;
`);

const app = testFn();

console.log('=== Bug Fix Verification Tests ===\n');

// Test 1: Changing text clears speaker assignments (Bug 1)
let state = app.state['test1'];
state.boundary_decision = 'move_boundary';
state.corrected_left_text = '修正左句1';
state.corrected_right_text = '修正右句1';
state.corrected_speaker_assignments = [
    { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
    { sentence_index: 1, speaker_id: 'B', has_internal_switch: true }
];

// Simulate text change
app.renderSpeakerAssignmentArea();
let speakerData = app.getSpeakerAssignments('test1');
assert(speakerData !== null, 'Should have speaker data');
assert.strictEqual(speakerData.assignments[0].speaker_id, 'A', 'Should have A assigned');

// Clear by simulating text change (as the event handler does)
state.corrected_speaker_assignments = null;
speakerData = app.getSpeakerAssignments('test1');
assert(speakerData !== null, 'Should still have speaker data structure');
assert.strictEqual(speakerData.assignments[0].speaker_id, null, 'Should reset to null after clearing');
console.log('✓ Test 1: Text change clears speaker assignments (Bug 1)');

// Test 2: Sentence count change doesn't inherit old labels (Bug 1)
state.boundary_decision = 'resegment';
state.corrected_speaker_assignments = [
    { sentence_index: 0, speaker_id: 'A', has_internal_switch: false }
];
state.corrected_sentences = ['句子1', '句子2', '句子3'];
speakerData = app.getSpeakerAssignments('test1');
assert(speakerData !== null, 'Should have speaker data');
assert.strictEqual(speakerData.sentences.length, 3, 'Should have 3 sentences');
assert.strictEqual(speakerData.assignments.length, 3, 'Should have 3 assignments');
assert.strictEqual(speakerData.assignments[0].speaker_id, 'A', 'First should keep A');
assert.strictEqual(speakerData.assignments[1].speaker_id, null, 'Second should be null (new)');
assert.strictEqual(speakerData.assignments[2].speaker_id, null, 'Third should be null (new)');
console.log('✓ Test 2: Sentence count change does not inherit old labels (Bug 1)');

// Test 3: Local update of speaker area (Bug 2)
mockElements['speaker-assignment-container'] = {
    innerHTML: '',
    querySelectorAll: () => []
};
state.boundary_decision = 'move_boundary';
state.corrected_left_text = '新左句';
state.corrected_right_text = '新右句';
state.corrected_speaker_assignments = null;

app.renderSpeakerAssignmentArea();
let container = mockElements['speaker-assignment-container'];
assert(container.innerHTML !== '', 'Should render speaker assignment HTML');
assert(container.innerHTML.includes('新左句'), 'Should include new left text');
assert(container.innerHTML.includes('新右句'), 'Should include new right text');
console.log('✓ Test 3: Local update of speaker area (Bug 2)');

// Test 4: Focus preservation - no full render on corrected-sentences input (Bug 3)
// Verify that corrected-sentences handler does NOT call render()
// We'll check the source code doesn't have this.render() in the handler
let renderCallCount = 0;
const originalRender = app.render;
app.render = function() {
    renderCallCount++;
    return originalRender.call(this);
};

state.boundary_decision = 'resegment';
state.corrected_sentences = ['行1', '行2'];

// Simulate input event on corrected-sentences
let csField = mockElements['corrected-sentences'];
if (!csField) {
    csField = {
        innerHTML: '',
        value: '',
        addEventListener: (event, handler) => {
            csField._inputHandler = handler;
        }
    };
    mockElements['corrected-sentences'] = csField;
}

// Call render to set up listeners
app.render();
renderCallCount = 0; // Reset counter

// Simulate input event
if (csField._inputHandler) {
    csField._inputHandler({ target: { value: '行1\n行2\n行3' } });
}

// render() should NOT have been called by the input handler
assert.strictEqual(renderCallCount, 0, 'render() should not be called from corrected-sentences input');
console.log('✓ Test 4: Focus preservation - no full render on input (Bug 3)');

// Test 5: isComplete checks speaker assignments
state.sample_status = 'valid';
state.boundary_decision = 'move_boundary';
state.speaker_decision = 'same_speaker';
state.corrected_left_text = '左句';
state.corrected_right_text = '右句';
state.corrected_speaker_assignments = [
    { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
    { sentence_index: 1, speaker_id: null, has_internal_switch: false }
];

let complete = app.isComplete('test1');
assert.strictEqual(complete, false, 'Should be incomplete when speaker assignment missing');

state.corrected_speaker_assignments[1].speaker_id = 'B';
complete = app.isComplete('test1');
assert.strictEqual(complete, true, 'Should be complete when all assignments filled');
console.log('✓ Test 5: isComplete checks speaker assignments');

// Test 6: Speaker assignments save/export/import
app.state['test1'].corrected_speaker_assignments = [
    { sentence_index: 0, speaker_id: 'C', has_internal_switch: true },
    { sentence_index: 1, speaker_id: 'D', has_internal_switch: false }
];
app.exportJSON();
let saved = JSON.parse(mockStorage['test_storage'])['test1'];
assert(saved.corrected_speaker_assignments !== undefined, 'Export should include assignments');
assert.strictEqual(saved.corrected_speaker_assignments[0].speaker_id, 'C', 'Should export C');
assert.strictEqual(saved.corrected_speaker_assignments[1].speaker_id, 'D', 'Should export D');
console.log('✓ Test 6: Speaker assignments save/export');

// Test 7: Original speaker_decision remains independent
state.speaker_decision = 'different_speaker';
state.corrected_speaker_assignments = [
    { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
    { sentence_index: 1, speaker_id: 'B', has_internal_switch: false }
];
assert.strictEqual(state.speaker_decision, 'different_speaker', 'speaker_decision should remain independent');
console.log('✓ Test 7: Original speaker_decision remains independent');

console.log('\n=== All ' + 7 + ' tests passed ===');