import csv
import gzip
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "experiments" / "dictionary_coverage_report.py"


def test_dictionary_coverage_report():
    with TemporaryDirectory() as directory:
        run_coverage_checks(Path(directory))


def run_coverage_checks(d):
    def word(text, reading, candidates):
        return {
            "text": text,
            "reading": reading,
            "part_of_speech": ["名詞"],
            "lemma_candidates": candidates,
        }
    sents = [
     {"index": 0, "learning_words": [word("食べた","タベタ",["食べる","食べ"]), word("行く","イク",["行く","往く"]), word("橋","ハシ",["橋"])]},
     {"index": 1, "learning_words": [word("雨","アメ",["雨"]), word("箸","ハシ",["箸"]), word("未知","ミチ",["未知"]), word("ん","ン",[]),
                                     word("食べた","タベタ",["食べる","食べ"]), word("ほし","ホシ",["星","干し"]), word("旧","キュウ",["旧"])]},
    ]
    data = {"schema_version": "x", "segments": [{"sentences": sents}],
            "subtitles": [{"source_sentence_index": 0, "clickable_learning_word_indexes": [0,1,2]},
                          {"source_sentence_index": 1, "clickable_learning_word_indexes": [0,1,4,5]}]}
    (d/"in.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    def rec(word, glosses, **kw):
        r = {"word": word, "lang_code": "ja", "pos": "noun", "senses": [{"glosses": glosses}], "sounds": []}
        r.update(kw)
        return r
    with gzip.open(d/"k.gz", "wt", encoding="utf-8") as f:
        for r in [rec("食べる",["吃"]), rec("食べ",["食物"]), rec("行く",["去"]), rec("往く",["去"]),
                  rec("橋",["桥"],sounds=[{"other":"はし"}]), rec("橋",["桥"],sounds=[{"other":"ばし"}]),
                  rec("雨",["雨"]), rec("箸",["筷"],sounds=[{"other":"はし"}]),
                  rec("星",["星"],sounds=[{"other":"せい"}]), rec("干し",["干"],sounds=[{"other":"ほし"}])]:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    def gl(t): return [{"type":"structured-content","content":{"tag":"div","data":{"content":"glossary"},"content":[t]}}]
    rows = [["食べる","たべる","","",0,gl("吃"),100,""], ["食べ","たべ","","",0,gl("x"),101,""],
            ["行く","いく","","",0,gl("去"),200,""], ["往く","いく","","",0,gl("去"),200,""],
            ["橋","はし","","",0,gl("桥"),300,""], ["橋","きょう","","",0,gl("桥"),301,""],
            ["雨","ゆう","","",0,gl("雨"),400,""],
            ["箸","はし","","",0,gl("筷"),0,""], ["箸","はし","","",0,gl("筷2"),0,""], ["箸","はし","","",0,[],-5,""],
            ["星","ほし","","",0,gl("星"),500,""], ["干し","せい","","",0,gl("干"),501,""],
            ["旧","きゅう","","",0,[],-9,""]]
    with zipfile.ZipFile(d / "j.zip", "w") as archive:
        archive.writestr("term_bank_1.json", json.dumps(rows, ensure_ascii=False))
    sha = hashlib.sha256((d/"j.zip").read_bytes()).hexdigest()
    shain = hashlib.sha256((d/"in.json").read_bytes()).hexdigest()
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--listening-json", str(d/"in.json"), "--expected-input-sha256", shain,
                        "--kaikki", str(d/"k.gz"), "--jitendex", str(d/"j.zip"), "--jitendex-sha256", sha,
                        "--output", str(d/"o.json"), "--csv-output", str(d/"o.csv")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    rep = json.loads((d/"o.json").read_text(encoding="utf-8"))
    den = rep["denominators"]
    assert (den["all_occurrences"], den["clickable_positions"], den["unique_query_keys"]) == (10, 7, 9), den
    rows_csv = {}
    with (d / "o.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            rows_csv.setdefault(row["text"], row)
    A, B = rep["tables"]["all_occurrences"]["A"], rep["tables"]["all_occurrences"]["B"]
    # first-hit unique but all candidates multiple: 食べた x2 + ほし (A and B), 行く (A only)
    assert A["first_hit_unique_all_candidates_multiple"] == 4 and B["first_hit_unique_all_candidates_multiple"] == 3
    # same entry via two candidates: B 行く/往く share sequence 200 -> one entry; A has two headwords
    k = rows_csv["行く"]
    assert k["A_status"] == "full_multiple" and k["B_status"] == "full_unique", k
    # surface-form reading narrowing
    h = rows_csv["橋"]
    assert h["A_surface_reading"] == "agree" and h["A_surface_narrowed"] == "True" and h["B_surface_narrowed"] == "True", h
    # missing / conflict
    a = rows_csv["雨"]
    assert a["A_surface_reading"] == "source_missing" and a["B_surface_reading"] == "conflict", a
    # no-sequence rows kept per row, redirect not counted toward coverage
    c = rows_csv["箸"]
    assert c["B_status"] == "full_multiple" and c["B_full_entries"] == "2" and c["B_redirect_entries"] == "1", c
    # redirect only -> not covered
    o = rows_csv["旧"]
    assert o["B_status"] == "redirect_only" and o["B_full_entries"] == "0" and o["B_redirect_entries"] == "1", o
    assert o["A_status"] == "not_found"
    # reading not applicable reasons
    assert rows_csv["ほし"]["A_surface_reading"] == "not_applicable_no_surface_form_hit"
    # cross-writing coincidence: A 星=せい/干し=ほし, B 星=ほし/干し=せい -> per-headword conflict, NOT intersect
    assert rows_csv["ほし"]["A_to_B_link"] == "reading_conflict", rows_csv["ほし"]
    # per-headword positive control: 橋 A readings {はし,ばし} vs B {はし,きょう} -> intersect
    assert rows_csv["橋"]["A_to_B_link"] == "reading_intersect"
    assert rep["reconciles"] is True
    assert "A keeps Kaikki records" in rep["definitions"]
    assert "at least one identical written form" in rep["definitions"]
    assert "sample Chinese senses" in rep["definitions"]
    for t in rep["tables"].values():
        assert t["A"]["status_sum_equals_n"] and t["B"]["status_sum_equals_n"] and t["A_to_B_link_sum_equals_A_full_hits"]
