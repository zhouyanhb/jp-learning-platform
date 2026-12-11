from types import SimpleNamespace
import pytest
from experiments.benchmark_mfa_dictionary_reuse import install_dictionary_rows_cache


def test_cache_preserves_order_values_and_fresh_iteration(tmp_path):
    dictionary = tmp_path/'dictionary'; dictionary.write_text('source')
    other = tmp_path/'other'; other.write_text('other')
    rows = (('b', ('b',), .5), ('a', ('a',), None))
    calls = []
    def parse(path):
        calls.append(path)
        return iter(rows)
    module = SimpleNamespace(parse_dictionary_file=parse)
    metadata = install_dictionary_rows_cache(module, dictionary)
    assert metadata['rows'] == 2
    assert tuple(module.parse_dictionary_file(dictionary)) == rows
    assert tuple(module.parse_dictionary_file(dictionary)) == rows
    assert len(calls) == 1
    assert tuple(module.parse_dictionary_file(other)) == rows
    assert len(calls) == 2


def test_mutable_parser_output_is_rejected(tmp_path):
    dictionary = tmp_path/'dictionary'; dictionary.write_text('source')
    original = lambda path: iter([('a', ['a'])])
    module = SimpleNamespace(parse_dictionary_file=original)
    with pytest.raises(ValueError, match='immutable'):
        install_dictionary_rows_cache(module, dictionary)
    assert module.parse_dictionary_file is original
