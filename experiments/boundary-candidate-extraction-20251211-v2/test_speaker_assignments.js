const assert = require('assert');

// Mock DOM environment
const mockStorage = {};
global.localStorage = {
    getItem: (key) => mockStorage[key] || null,
    setItem: (key, value) => { mockStorage[key] = value; },
    removeItem: (key) => { delete mockStorage[key]; }
};

global.document = {
    getElementById: (id) => ({
        innerHTML: '',
        textContent: '',
        value: '',
        style: {},
        addEventListener: () => {},
        querySelectorAll: () => [],
        classList: { toggle: () => {} }
    }),
    querySelectorAll: (sel) => [],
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

// Extract JS from generated HTML
const fs = require('fs');
const html = fs.readFileSync('./annotation_output_v3/blind_annotation.html', 'utf-8');
const jsMatch = html.match(/<script>([\s\S]*?)<\/script>/);
assert(jsMatch, 'Should find script tag');

const jsCode = jsMatch[1];

// Mock FileReader and URL
global.FileReader = class {
    readAsText() {}
};
global.URL = { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} };
global.Blob = class {};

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
            left_text: '左句测试',
            right_text: '右句测试',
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

console.log('=== Speaker Assignment Tests ===\n');

// Test 1: Initial state has null speaker assignments
let state = app.state['test1'];
assert.strictEqual(state.corrected_speaker_assignments, null, 'Initial state should have null speaker assignments');
console.log('✓ Test 1: Initial state has null speaker assignments');

// Test 2: getSpeakerAssignments returns null when no correction
let result = app.getSpeakerAssignments('test1');
assert.strictEqual(result, null, 'Should return null when no correction chosen');
console.log('✓ Test 2: getSpeakerAssignments returns null when no correction chosen');

// Test 3: Set boundary to move_boundary and add text
state.boundary_decision = 'move_boundary';
state.corrected_left_text = '修正左句1';
state.corrected_right_text = '修正右句1';
result = app.getSpeakerAssignments('test1');
assert(result !== null, 'Should return data when move_boundary selected');
assert.strictEqual(result.sentences.length, 2, 'Should have 2 sentences');
assert.strictEqual(result.assignments.length, 2, 'Should have 2 assignments');
assert.strictEqual(result.sentences[0], '修正左句1', 'First sentence should match');
assert.strictEqual(result.sentences[1], '修正右句1', 'Second sentence should match');
console.log('✓ Test 3: getSpeakerAssignments works with move_boundary');

// Test 4: Speaker assignments default to null
assert.strictEqual(result.assignments[0].speaker_id, null, 'First speaker_id should be null');
assert.strictEqual(result.assignments[1].speaker_id, null, 'Second speaker_id should be null');
assert.strictEqual(result.assignments[0].has_internal_switch, false, 'has_internal_switch should be false');
console.log('✓ Test 4: Speaker assignments default to null');

// Test 5: Export includes speaker assignments
app.state['test1'].corrected_speaker_assignments = [
    { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
    { sentence_index: 1, speaker_id: 'B', has_internal_switch: true }
];
app.exportJSON();
let savedRaw = mockStorage['test_storage'];
assert(savedRaw, 'Should have saved state');
let exportResult = JSON.parse(savedRaw)['test1'];
assert(exportResult.corrected_speaker_assignments !== undefined, 'Export should include corrected_speaker_assignments');
assert.strictEqual(exportResult.corrected_speaker_assignments.length, 2, 'Should export 2 assignments');
assert.strictEqual(exportResult.corrected_speaker_assignments[0].speaker_id, 'A', 'First should be A');
assert.strictEqual(exportResult.corrected_speaker_assignments[1].speaker_id, 'B', 'Second should be B');
console.log('✓ Test 5: Export includes speaker assignments');

// Test 6: Import restores speaker assignments
const mockFile = { name: 'test.json' };
const mockReader = { onload: null };
global.FileReader = class {
    readAsText(file) {
        const data = [{
            stable_id: 'test1',
            boundary_decision: 'move_boundary',
            speaker_decision: 'same_speaker',
            notes: 'test note',
            corrected_left_text: 'imported left',
            corrected_right_text: 'imported right',
            corrected_sentences: null,
            corrected_speaker_assignments: [
                { sentence_index: 0, speaker_id: 'C', has_internal_switch: true },
                { sentence_index: 1, speaker_id: 'D', has_internal_switch: false }
            ]
        }];
        setTimeout(() => {
            this.onload({ target: { result: JSON.stringify(data) } });
        }, 0);
    }
};

app.importJSON(mockFile);
setTimeout(() => {
    state = app.state['test1'];
    assert(state.corrected_speaker_assignments !== null, 'Should import speaker assignments');
    assert.strictEqual(state.corrected_speaker_assignments[0].speaker_id, 'C', 'Imported first should be C');
    assert.strictEqual(state.corrected_speaker_assignments[1].speaker_id, 'D', 'Imported second should be D');
    assert.strictEqual(state.corrected_speaker_assignments[0].has_internal_switch, true, 'First should have internal switch');
    console.log('✓ Test 6: Import restores speaker assignments');
    
    // Test 7: Backward compatibility - import without speaker assignments
    const mockFile2 = { name: 'test2.json' };
    global.FileReader = class {
        readAsText(file) {
            const data = [{
                stable_id: 'test1',
                boundary_decision: 'keep',
                speaker_decision: 'different_speaker',
                notes: 'old import',
                corrected_left_text: null,
                corrected_right_text: null,
                corrected_sentences: null
            }];
            setTimeout(() => {
                this.onload({ target: { result: JSON.stringify(data) } });
            }, 0);
        }
    };
    
    app.importJSON(mockFile2);
    setTimeout(() => {
        state = app.state['test1'];
        assert.strictEqual(state.corrected_speaker_assignments, null, 'Should default to null when not in import');
        console.log('✓ Test 7: Backward compatible import (null when missing)');
        
        console.log('\n=== All ' + 7 + ' tests passed ===');
    }, 10);
}, 10);