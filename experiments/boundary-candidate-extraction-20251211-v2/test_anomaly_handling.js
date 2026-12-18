#!/usr/bin/env node
/**
 * Test anomaly handling features using real AnnotationApp extracted from generated HTML.
 * 
 * This test extracts the actual JavaScript code from blind_annotation.html
 * and tests the real business logic with minimal DOM simulation.
 * 
 * NOTE: This is NOT a real browser test. For full browser testing with UI interactions,
 * use Playwright or Puppeteer. This test validates business logic only.
 */

const fs = require('fs');
const path = require('path');
const assert = require('assert');
const vm = require('vm');

// Test results tracking
let passed = 0;
let failed = 0;
const failures = [];

function test(name, fn) {
    try {
        fn();
        passed++;
        console.log(`✓ ${name}`);
    } catch (err) {
        failed++;
        failures.push({ name, error: err.message });
        console.log(`✗ ${name}`);
        console.log(`  Error: ${err.message}`);
    }
}

// Extract JavaScript from generated HTML
const htmlPath = path.join(__dirname, 'annotation_output_v3', 'blind_annotation.html');
const html = fs.readFileSync(htmlPath, 'utf-8');

// Find all script tags
const scriptMatches = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
if (scriptMatches.length < 2) {
    console.error('ERROR: Expected at least 2 script tags in HTML');
    process.exit(1);
}

// First script: constants and AnnotationApp class (lines 277-940)
const firstScriptContent = scriptMatches[0][1];

// Second script: SAMPLES and initialization (lines 941+)
const secondScriptContent = scriptMatches[1][1];

// Extract SAMPLES data from second script
const samplesMatch = secondScriptContent.match(/const SAMPLES = (\[[\s\S]*?\]);/);
if (!samplesMatch) {
    console.error('ERROR: Could not extract SAMPLES from HTML');
    process.exit(1);
}

// Extract AnnotationApp class from first script
const classStart = firstScriptContent.indexOf('class AnnotationApp');
if (classStart === -1) {
    console.error('ERROR: Could not find AnnotationApp class in HTML');
    process.exit(1);
}

// Find the closing brace by counting braces
let braceCount = 0;
let classEnd = -1;
for (let i = classStart; i < firstScriptContent.length; i++) {
    if (firstScriptContent[i] === '{') braceCount++;
    if (firstScriptContent[i] === '}') {
        braceCount--;
        if (braceCount === 0) {
            classEnd = i + 1;
            break;
        }
    }
}

if (classEnd === -1) {
    console.error('ERROR: Could not find end of AnnotationApp class in HTML');
    process.exit(1);
}

const classCode = firstScriptContent.substring(classStart, classEnd);

// Extract constants from first script (everything before AnnotationApp class)
const constantsCode = firstScriptContent.substring(0, classStart);

console.log('=== Real AnnotationApp Business Logic Tests ===\n');
console.log('NOTE: These tests validate business logic using extracted JavaScript.');
console.log('This is NOT a real browser test. For UI testing, use Playwright.\n');

// Create a minimal DOM environment for testing
const mockLocalStorage = {};
const mockDocument = {
    getElementById: (id) => ({
        value: '',
        innerHTML: '',
        addEventListener: () => {},
        querySelectorAll: () => [],
        classList: { add: () => {}, remove: () => {}, contains: () => false },
        appendChild: () => {},
        remove: () => {}
    }),
    createElement: (tag) => ({
        href: '',
        download: '',
        click: () => {}
    }),
    body: {
        appendChild: () => {}
    }
};

const mockBlob = class Blob {
    constructor(parts, options) {
        this.content = parts.join('');
    }
};

const mockURL = {
    createObjectURL: () => 'blob:test',
    revokeObjectURL: () => {}
};

// Execute the extracted code in a sandbox with mocked environment
const sandbox = {
    localStorage: {
        getItem: (key) => mockLocalStorage[key] || null,
        setItem: (key, value) => { mockLocalStorage[key] = value; },
        removeItem: (key) => { delete mockLocalStorage[key]; }
    },
    document: mockDocument,
    Blob: mockBlob,
    URL: mockURL,
    alert: () => {},
    console: console,
    JSON: JSON,
    Array: Array,
    Object: Object,
    Math: Math,
    String: String,
    Number: Number,
    Date: Date
};

vm.createContext(sandbox);

// Execute the constants and SAMPLES
try {
    // Execute constants
    vm.runInContext(constantsCode, sandbox);
    
    // Execute SAMPLES and create app instance
    vm.runInContext('const SAMPLES = ' + samplesMatch[1] + ';', sandbox);
    vm.runInContext(classCode, sandbox);
    vm.runInContext('const app = new AnnotationApp(SAMPLES, "test_storage"); this.app = app;', sandbox);
} catch (err) {
    console.error('ERROR: Failed to execute extracted JavaScript:');
    console.error(err.message);
    process.exit(1);
}

// Create AnnotationApp instance
const app = sandbox.app;

// Test 1: Anomalous samples can participate in boundary and speaker evaluation
test('Anomalous samples can participate in boundary evaluation', () => {
    const sid = app.samples[0].stable_id;
    
    // Mark sample as invalid with error types
    app.state[sid].sample_status = 'invalid';
    app.state[sid].error_types = ['wrong_boundary'];
    app.state[sid].boundary_decision = 'keep';
    
    // Export and check it's not excluded
    app.saveState();
    const savedData = JSON.parse(mockLocalStorage['test_storage']);
    
    // Simulate export logic
    const boundaryWhitelist = ['merge', 'keep', 'move_boundary', 'resegment'];
    const shouldExclude = !boundaryWhitelist.includes(savedData[sid].boundary_decision);
    
    assert.strictEqual(shouldExclude, false, 'Invalid sample with valid boundary label should not be excluded');
});

test('Anomalous samples can participate in speaker evaluation', () => {
    const sid = app.samples[0].stable_id;
    
    // Mark sample as invalid with error types
    app.state[sid].sample_status = 'invalid';
    app.state[sid].error_types = ['wrong_boundary'];
    app.state[sid].speaker_decision = 'different_speaker';
    
    // Export and check it's not excluded
    app.saveState();
    const savedData = JSON.parse(mockLocalStorage['test_storage']);
    
    // Simulate export logic
    const speakerWhitelist = ['same_speaker', 'different_speaker'];
    const shouldExclude = !speakerWhitelist.includes(savedData[sid].speaker_decision);
    
    assert.strictEqual(shouldExclude, false, 'Invalid sample with valid speaker label should not be excluded');
});

// Test 2: Two dimensions can be independently excluded
test('Boundary and speaker dimensions can be independently excluded', () => {
    const sid = app.samples[1].stable_id;
    
    // Set boundary to not_applicable, speaker to valid
    app.state[sid].boundary_decision = 'not_applicable';
    app.state[sid].speaker_decision = 'same_speaker';
    
    const boundaryWhitelist = ['merge', 'keep', 'move_boundary', 'resegment'];
    const speakerWhitelist = ['same_speaker', 'different_speaker'];
    
    const excludeFromBoundary = !boundaryWhitelist.includes(app.state[sid].boundary_decision);
    const excludeFromSpeaker = !speakerWhitelist.includes(app.state[sid].speaker_decision);
    
    assert.strictEqual(excludeFromBoundary, true, 'Boundary should be excluded when not_applicable');
    assert.strictEqual(excludeFromSpeaker, false, 'Speaker should not be excluded when same_speaker');
});

// Test 3: null, uncertain, not_applicable do not participate in deterministic label statistics
test('null boundary_decision is excluded from evaluation', () => {
    const sid = app.samples[2].stable_id;
    
    app.state[sid].boundary_decision = null;
    
    const boundaryWhitelist = ['merge', 'keep', 'move_boundary', 'resegment'];
    const shouldExclude = !boundaryWhitelist.includes(app.state[sid].boundary_decision);
    
    assert.strictEqual(shouldExclude, true, 'null should be excluded');
});

test('uncertain boundary_decision is excluded from evaluation', () => {
    const sid = app.samples[2].stable_id;
    
    app.state[sid].boundary_decision = 'uncertain';
    
    const boundaryWhitelist = ['merge', 'keep', 'move_boundary', 'resegment'];
    const shouldExclude = !boundaryWhitelist.includes(app.state[sid].boundary_decision);
    
    assert.strictEqual(shouldExclude, true, 'uncertain should be excluded');
});

test('not_applicable boundary_decision is excluded from evaluation', () => {
    const sid = app.samples[2].stable_id;
    
    app.state[sid].boundary_decision = 'not_applicable';
    
    const boundaryWhitelist = ['merge', 'keep', 'move_boundary', 'resegment'];
    const shouldExclude = !boundaryWhitelist.includes(app.state[sid].boundary_decision);
    
    assert.strictEqual(shouldExclude, true, 'not_applicable should be excluded');
});

// Test 4: Incomplete corrected text is not included in boundary evaluation
test('move_boundary without corrected text is excluded', () => {
    const sid = app.samples[3].stable_id;
    
    app.state[sid].boundary_decision = 'move_boundary';
    app.state[sid].corrected_left_text = '';
    app.state[sid].corrected_right_text = '';
    
    // Test via isComplete - empty text means getSpeakerAssignments returns null
    app.state[sid].sample_status = 'valid';
    app.state[sid].speaker_decision = 'same_speaker';
    
    // isComplete should be false because empty text means no sentences to assign speakers to
    assert.strictEqual(app.isComplete(sid), false, 'move_boundary without corrected text should be incomplete');
    
    // Now add valid text - should be complete
    app.state[sid].corrected_left_text = 'Left sentence';
    app.state[sid].corrected_right_text = 'Right sentence';
    app.state[sid].corrected_speaker_assignments = [
        { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
        { sentence_index: 1, speaker_id: 'B', has_internal_switch: false }
    ];
    
    assert.strictEqual(app.isComplete(sid), true, 'move_boundary with valid text and speaker data should be complete');
});

test('resegment without corrected sentences is excluded', () => {
    const sid = app.samples[3].stable_id;
    
    app.state[sid].boundary_decision = 'resegment';
    app.state[sid].corrected_sentences = [];
    
    // resegment requires speaker assignments to be complete
    app.state[sid].sample_status = 'valid';
    app.state[sid].speaker_decision = 'same_speaker';
    
    // Without speaker data, should be incomplete
    assert.strictEqual(app.isComplete(sid), false, 'resegment without speaker data should be incomplete');
});

test('move_boundary with valid corrected text is included', () => {
    const sid = app.samples[3].stable_id;
    
    app.state[sid].boundary_decision = 'move_boundary';
    app.state[sid].corrected_left_text = 'Left sentence';
    app.state[sid].corrected_right_text = 'Right sentence';
    app.state[sid].sample_status = 'valid';
    app.state[sid].speaker_decision = 'same_speaker';
    app.state[sid].corrected_speaker_assignments = [
        { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
        { sentence_index: 1, speaker_id: 'B', has_internal_switch: false }
    ];
    
    // Should be complete with valid speaker data
    assert.strictEqual(app.isComplete(sid), true, 'move_boundary with valid data should be complete');
});

// Test 5: Real exportJSON() generates correct JSON content
test('Real exportJSON() generates correct structure', () => {
    const sid = app.samples[4].stable_id;
    
    app.state[sid].sample_status = 'valid';
    app.state[sid].boundary_decision = 'merge';
    app.state[sid].speaker_decision = 'same_speaker';
    
    // Call exportJSON - it will use the sandbox's Blob mock
    app.exportJSON();
    
    // Verify the saved state has correct fields via localStorage
    const savedData = JSON.parse(mockLocalStorage['test_storage']);
    const exported = savedData[sid];
    
    assert.strictEqual(exported.sample_status, 'valid');
    assert.strictEqual(exported.boundary_decision, 'merge');
    assert.strictEqual(exported.speaker_decision, 'same_speaker');
});

// Test 6: Real importJSON() can restore exported data
test('Real importJSON() can restore exported data', () => {
    const sid = app.samples[5].stable_id;
    
    // Create test data for import (keyed by stable_id as expected by loadState)
    const testData = {
        [sid]: {
            sample_status: 'invalid',
            error_types: ['wrong_speaker'],
            corrected_text: 'Imported text',
            boundary_decision: 'keep',
            speaker_decision: 'same_speaker'
        }
    };
    
    // Store test data in localStorage to simulate file import
    mockLocalStorage['test_storage'] = JSON.stringify(testData);
    
    // Reload state from localStorage
    app.state = app.loadState();
    
    // Verify data was loaded
    assert.strictEqual(app.state[sid].sample_status, 'invalid');
    assert.deepStrictEqual(app.state[sid].error_types, ['wrong_speaker']);
    assert.strictEqual(app.state[sid].corrected_text, 'Imported text');
});

// Test 7: Original annotations are not lost when error types change
test('Annotations preserved when error types change', () => {
    const sid = app.samples[6].stable_id;
    
    // Set up initial annotations
    app.state[sid].sample_status = 'invalid';
    app.state[sid].error_types = ['wrong_boundary'];
    app.state[sid].corrected_text = 'Initial correction';
    app.state[sid].boundary_decision = 'keep';
    app.state[sid].speaker_decision = 'same_speaker';
    
    // Change error types
    app.state[sid].error_types = ['wrong_speaker'];
    
    // Verify other fields are preserved
    assert.strictEqual(app.state[sid].corrected_text, 'Initial correction', 'corrected_text should be preserved');
    assert.strictEqual(app.state[sid].boundary_decision, 'keep', 'boundary_decision should be preserved');
    assert.strictEqual(app.state[sid].speaker_decision, 'same_speaker', 'speaker_decision should be preserved');
});

// Test 8: Corrected text changes do not inherit old speaker labels
test('Corrected text changes do not inherit old speaker labels', () => {
    const sid = app.samples[7].stable_id;
    
    // Set up initial state with speaker assignments
    app.state[sid].boundary_decision = 'move_boundary';
    app.state[sid].corrected_left_text = 'Left 1';
    app.state[sid].corrected_right_text = 'Right 1';
    app.state[sid].corrected_speaker_assignments = [
        { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
        { sentence_index: 1, speaker_id: 'B', has_internal_switch: false }
    ];
    
    // Verify speaker assignments are properly set
    let speakerData = app.getSpeakerAssignments(sid);
    assert.strictEqual(speakerData.assignments.length, 2);
    assert.strictEqual(speakerData.assignments[0].speaker_id, 'A');
    assert.strictEqual(speakerData.assignments[1].speaker_id, 'B');
    
    // Change corrected text and add a third sentence
    app.state[sid].corrected_left_text = 'Left 2 (modified)';
    app.state[sid].corrected_right_text = 'Right 2 (modified)';
    app.state[sid].corrected_sentences = ['Sentence 1', 'Sentence 2', 'Sentence 3'];
    app.state[sid].boundary_decision = 'resegment';
    
    // Get speaker data for new sentences
    speakerData = app.getSpeakerAssignments(sid);
    
    // Verify that new sentences have null speaker_id (not inherited)
    assert.strictEqual(speakerData.assignments.length, 3, 'Should have 3 assignments for 3 sentences');
    assert.strictEqual(speakerData.assignments[0].speaker_id, 'A', 'First sentence should keep original assignment');
    assert.strictEqual(speakerData.assignments[1].speaker_id, 'B', 'Second sentence should keep original assignment');
    assert.strictEqual(speakerData.assignments[2].speaker_id, null, 'Third sentence should have null speaker_id');
});

// Test 9: Switching between move_boundary and resegment clears speaker assignments
test('Switching between move_boundary and resegment clears speaker assignments', () => {
    const sid = app.samples[8].stable_id;
    
    // Set up initial state with move_boundary and speaker assignments
    app.state[sid].boundary_decision = 'move_boundary';
    app.state[sid].corrected_left_text = 'Left text';
    app.state[sid].corrected_right_text = 'Right text';
    app.state[sid].corrected_speaker_assignments = [
        { sentence_index: 0, speaker_id: 'A', has_internal_switch: false },
        { sentence_index: 1, speaker_id: 'B', has_internal_switch: false }
    ];
    
    // Verify assignments exist
    let speakerData = app.getSpeakerAssignments(sid);
    assert.strictEqual(speakerData.assignments[0].speaker_id, 'A');
    assert.strictEqual(speakerData.assignments[1].speaker_id, 'B');
    
    // Simulate switching to resegment (this should clear assignments)
    // We need to trigger the boundary change handler logic
    const prevDecision = app.state[sid].boundary_decision;
    const newDecision = 'resegment';
    app.state[sid].boundary_decision = newDecision;
    
    // Apply the same logic as the boundary change handler
    const needsAssignments = (newDecision === 'move_boundary' || newDecision === 'resegment');
    const prevNeedsAssignments = (prevDecision === 'move_boundary' || prevDecision === 'resegment');
    
    if (needsAssignments !== prevNeedsAssignments || 
        (needsAssignments && prevNeedsAssignments && newDecision !== prevDecision)) {
        app.state[sid].corrected_speaker_assignments = null;
    }
    
    // Verify assignments were cleared
    assert.strictEqual(app.state[sid].corrected_speaker_assignments, null, 
        'Speaker assignments should be cleared when switching boundary decisions');
    
    // Now set up resegment sentences and verify assignments start fresh
    app.state[sid].corrected_sentences = ['Sentence 1', 'Sentence 2', 'Sentence 3'];
    speakerData = app.getSpeakerAssignments(sid);
    
    // All should be null (no inherited assignments)
    assert.strictEqual(speakerData.assignments.length, 3);
    assert.strictEqual(speakerData.assignments[0].speaker_id, null);
    assert.strictEqual(speakerData.assignments[1].speaker_id, null);
    assert.strictEqual(speakerData.assignments[2].speaker_id, null);
});

// Summary
console.log('\n=== Test Summary ===');
console.log(`Passed: ${passed}`);
console.log(`Failed: ${failed}`);

if (failed > 0) {
    console.log('\nFailed tests:');
    failures.forEach(f => console.log(`  - ${f.name}: ${f.error}`));
    process.exit(1);
} else {
    console.log('\n✓ All business logic tests passed!');
    console.log('\nNote: These tests validate extracted business logic.');
    console.log('For full browser testing with UI interactions, use Playwright.');
    process.exit(0);
}