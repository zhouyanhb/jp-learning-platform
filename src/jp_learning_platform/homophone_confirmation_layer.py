"""Attach explicit human evidence to diagnostic rows, never to production text."""
from copy import deepcopy


def attach_confirmations(rows, summary, source, input_sha256, catalog, *, candidate_role="reference"):
    """Join only exact saved-input identities and original source coordinates.

    Reference agreement is not confirmation. Missing, ambiguous and conflicting
    evidence remains visible and never becomes an automatic text correction.
    """
    if candidate_role not in {'reference', 'policy_selected'}:
        raise ValueError('Unknown confirmation candidate_role')
    if not isinstance(catalog, dict) or catalog.get('schema_version') != 1 or not isinstance(catalog.get('records'), list):
        raise ValueError('Expected confirmation catalog schema_version=1 and records list')
    records = catalog['records']
    seen = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError('Confirmation record must be an object')
        for field in ('id', 'input_artifact_sha256', 'source_sentence', 'original_text', 'confirmed_text', 'confirmation_scope'):
            if not isinstance(record.get(field), str) or not record[field]:
                raise ValueError(f'Confirmation record missing nonempty {field}')
        if record['id'] in seen:
            raise ValueError('Duplicate confirmation id')
        seen.add(record['id'])
        digest = record['input_artifact_sha256']
        if len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('Invalid input_artifact_sha256')
        if record['confirmation_scope'] not in {'wording', 'heard_word', 'reading_only', 'timing'}:
            raise ValueError('Unknown confirmation_scope')
        if not isinstance(record.get('evidence'), dict) or not all(
                isinstance(record['evidence'].get(k), str) and record['evidence'][k]
                for k in ('source', 'quote')):
            raise ValueError('Confirmation requires evidence source and quote')
        for key in ('segment_position', 'sentence_index', 'target_start', 'target_end'):
            if type(record.get(key)) is not int or record[key] < 0:
                raise ValueError(f'Invalid confirmation {key}')
        lo, hi = record['target_start'], record['target_end']
        if not lo < hi <= len(record['source_sentence']) or record['source_sentence'][lo:hi] != record['original_text']:
            raise ValueError('Confirmation source span does not match original_text')

    segments = source['context']['document']['segments']
    output_rows, output_summary = deepcopy((rows, summary))
    # Near rows may also be in CSV rows; keep the two output representations aligned.
    row_groups = [output_rows, output_summary.get('near_reading_rows', [])]
    matches = {}
    record_statuses = []
    for record in records:
        status = {'id': record['id']}
        if record['input_artifact_sha256'] != input_sha256:
            record_statuses.append({**status, 'status': 'different_input_artifact'})
            continue
        candidates = [seg for seg in segments if seg['position'] == record['segment_position']]
        if len(candidates) != 1 or record['sentence_index'] >= len(candidates[0]['sentences']):
            record_statuses.append({**status, 'status': 'source_location_not_unique_or_missing'})
            continue
        text = candidates[0]['sentences'][record['sentence_index']]['text']
        if text != record['source_sentence']:
            record_statuses.append({**status, 'status': 'source_text_mismatch'})
            continue
        if record['confirmation_scope'] not in {'wording', 'heard_word'}:
            record_statuses.append({**status, 'status': 'not_text_confirmation'})
            continue
        key = (record['segment_position'], record['sentence_index'], record['target_start'], record['target_end'])
        matches.setdefault(key, []).append(record)
        record_statuses.append({**status, 'status': 'validated_source_no_listed_difference'})

    attached_ids = set()
    for group in row_groups:
        for row in group:
            key = (row['segment'], row['sentence_index'], row['start_char'],
                   row['start_char'] + len(row['target_surface']))
            relevant = [r for r in matches.get(key, [])
                        if row['source_sentence'] == r['source_sentence']
                        and row['target_surface'] == r['original_text']]
            if not relevant:
                row['confirmation'] = {'status': 'not_connected'}
                continue
            values = {r['confirmed_text'] for r in relevant}
            if len(values) > 1:
                state = 'conflicting_confirmations'
            else:
                correct = next(iter(values))
                state = (('supports_reference_candidate' if candidate_role == 'reference' else 'supports_policy_selected_candidate')
                         if correct == row['candidate']
                         else 'supports_source' if correct == row['target_surface']
                         else 'supports_neither')
            row['confirmation'] = {
                'status': state,
                'evidence': [{k: r[k] for k in ('id', 'confirmed_text', 'confirmation_scope', 'evidence')}
                             for r in relevant],
                'note': 'Diagnostic evidence only; no text/time change or automatic application. '
                        'Evidence scope and historical audio identity limitations remain applicable.',
            }
            attached_ids.update(r['id'] for r in relevant)
    for item in record_statuses:
        if item['id'] in attached_ids:
            item['status'] = 'attached_to_listed_difference'
    output_summary['confirmation_layer'] = {
        'record_statuses': record_statuses,
        'candidate_role': candidate_role,
        'meaning': 'Only explicitly connected human evidence. Unlisted/unconfirmed differences are not labelled errors; '
                   'source-artifact matching does not establish historical audio identity or evidence correctness.',
    }
    return output_rows, output_summary
