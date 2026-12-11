"""Reproduce package-structure-only context counts; no term matching."""
import json
import zipfile
from collections import Counter
from pathlib import Path

PACKAGE = Path('input/dictionaries/jitendex-zh/v2026.08.11-zh.4/jitendex-yomitan-zh-full-review-dedup-20260927.zip')
source_types = Counter()
contexts = Counter()
content_values = Counter()
positive = set()
negative = set()
counts = Counter()

def walk(node, ancestors=()):
    if isinstance(node, dict):
        data = node.get('data')
        content = data.get('content') if isinstance(data, dict) else None
        if isinstance(content, str):
            content_values[content] += 1
        if isinstance(data, dict) and ('source' in data or 'source-type' in data):
            source_types[str(data.get('source-type'))] += 1
            contexts[json.dumps({'tag': node.get('tag'), 'content': content,
                                 'ancestor_content': ancestors[-3:]}, ensure_ascii=False, sort_keys=True)] += 1
        found = isinstance(data, dict) and content == 'redirect-glossary'
        for value in node.values():
            found = walk(value, ancestors + ((content,) if isinstance(content, str) else ())) or found
        return found
    if isinstance(node, list):
        found = False
        for value in node:
            found = walk(value, ancestors) or found
        return found
    return False

with zipfile.ZipFile(PACKAGE) as archive:
    for info in archive.infolist():
        if not info.filename.startswith('term_bank_'):
            continue
        for row in json.loads(archive.read(info)):
            sequence = row[6]
            redirected = walk(row[5])
            (negative if sequence < 0 else positive).add(sequence)
            counts[('negative' if sequence < 0 else 'positive') +
                   ('_with_redirect' if redirected else '_without_redirect')] += 1
counts.update(distinct_positive=len(positive), distinct_negative=len(negative),
              negative_abs_id_in_positive=sum(-n in positive for n in negative),
              negative_abs_id_missing=sum(-n not in positive for n in negative))
print(json.dumps({'sequence_redirect_check': dict(counts), 'observed_source_type_values': dict(source_types),
                  'observed_source_contexts': dict(contexts), 'data_content_values': dict(content_values)},
                 ensure_ascii=False, indent=2))
