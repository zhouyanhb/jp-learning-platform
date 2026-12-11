import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import zipfile

import pytest

SPEC = importlib.util.spec_from_file_location('dictionary_package_probe', Path(__file__).parents[1] / 'experiments/probe_dictionary_packages.py')
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def package(tmp_path, rows):
    path = tmp_path / 'fixture.zip'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('index.json', json.dumps({'title': 'synthetic', 'format': 3}))
        z.writestr('term_bank_1.json', json.dumps(rows))
    return path


def row(sequence=1):
    return ['synthetic', 'reading', '', '', 0,
            [{'type': 'structured-content', 'content': {'tag': 'span', 'data': {'origin': 'synthetic'}, 'content': 'synthetic'}}], sequence, '']


def test_kaikki_streams_and_reports_observed_fields_without_claiming_language(tmp_path):
    p = tmp_path / 'fixture.gz'
    with gzip.open(p, 'wt') as f:
        for x in [{'lang_code': 'ja', 'lang': '日語', 'pos': 'noun', 'senses': [{'glosses': ['synthetic']} ]},
                  {'lang_code': 'en', 'senses': []}, None]:
            f.write(json.dumps(x)+'\n')
        f.write('{broken\n')
    r = probe.probe_kaikki(p, 0)
    assert r['lines'] == 4 and r['undecodable_lines'] == 2
    assert r['japanese_entries'] == r['japanese_with_senses_glosses'] == 1
    assert r['japanese_samples_truncated'] == []
    assert 'not validated' in r['gloss_count_note']
    assert 'ja|日語' in r['language_values_all']
    assert r['japanese_nested_field_keys']['senses']['glosses'] == 1
    assert r['japanese_distinct_headwords'] == 0  # deliberately absent in fixture


def test_published_sha_mismatch_does_not_parse_zip(tmp_path):
    p = tmp_path / 'not-a-zip'; p.write_bytes(b'wrong download')
    r = probe.probe_jitendex(p, 0, '0'*64)
    assert r['inspection_status'] == 'not_inspected_sha256_mismatch'
    assert r['sha256_matches_published'] is False
    assert 'entries' not in r


def test_matching_sha_allows_structure_without_exporting_samples(tmp_path):
    p = package(tmp_path, [row(1), row(1), row(True), row(0)])
    r = probe.probe_jitendex(p, 0, probe.sha256_of(p))
    assert r['entries'] == 4
    assert r['distinct_positive_sequences'] == 1
    assert r['sequence_shared_by_multiple_entries'] == 1
    assert r['entries_without_positive_sequence'] == 2
    assert r['structured_content_data_keys_all']['origin'] == 4
    assert r['structured_content_object_keys']['type'] == 4
    assert not r['samples_truncated'] and not r['first_text_strings_truncated']
    assert 'does not verify JMdict' in r['sequence_note']


def test_duplicate_zip_names_rejected(tmp_path):
    p = package(tmp_path, [row()])
    with pytest.warns(UserWarning, match='Duplicate name'):
        with zipfile.ZipFile(p, 'a') as z: z.writestr('term_bank_1.json', '[]')
    with pytest.raises(ValueError, match='Duplicate ZIP'):
        probe.probe_jitendex(p, 0, probe.sha256_of(p))


def test_output_not_overwritten_and_inputs_not_changed(tmp_path):
    p = package(tmp_path, [row()]); before = p.read_bytes()
    output = tmp_path / 'report.json'; output.write_text('keep')
    with pytest.raises(SystemExit) as error:
        probe.main(['--jitendex', str(p), '--output', str(output)])
    assert error.value.code == 2 and output.read_text() == 'keep' and p.read_bytes() == before


def test_cli_sha_failure_writes_only_failure_evidence(tmp_path):
    p = tmp_path / 'bad.zip'; p.write_bytes(b'not a zip')
    output = tmp_path / 'report.json'
    assert probe.main(['--jitendex', str(p), '--output', str(output)]) == 2
    r = json.loads(output.read_text())
    assert r['jitendex']['inspection_status'] == 'not_inspected_sha256_mismatch'


def test_cli_success_preserves_input_and_reports_local_hash(tmp_path):
    p = package(tmp_path, [row()]); before = hashlib.sha256(p.read_bytes()).hexdigest()
    output = tmp_path / 'report.json'
    assert probe.main(['--jitendex',str(p),'--jitendex-sha256',before,'--samples','0','--output',str(output)]) == 0
    assert hashlib.sha256(p.read_bytes()).hexdigest() == before
    assert json.loads(output.read_text())['jitendex']['sha256_matches_published']


def test_negative_sample_count_is_rejected(tmp_path):
    with pytest.raises(SystemExit): probe.main(['--samples','-1','--output',str(tmp_path/'r')])
