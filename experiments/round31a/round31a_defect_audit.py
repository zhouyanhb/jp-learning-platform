#!/usr/bin/env python3
"""Round 31A: read-only population audit; fixed original-cue sample; standard library only."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import hashlib
import html
import json
from pathlib import Path
import tempfile
import wave
import sys

# PLAN_JSON inserted by the freezing step. Never alter selection after reviewing.
PLAN_JSON = '{\n  "schema": "round31a-frozen-sampling-plan-v1",\n  "seed": "jp-learning-platform-round31a-v1-20261217",\n  "sampling": "SHA-256 pseudo-random rank over seed|select|year-status|index; select lowest 10 without replacement in each year/status stratum; independent seed|order|year|index for presentation. No text, duration, risk, recommendation or labels used in selection.",\n  "population": 1352,\n  "sample_count": 60,\n  "recordings": {\n    "2025": {\n      "report_path": "output/round29g-shadow/acoustic-shadow-report.json",\n      "report_sha256": "4be513bc4f39694c46fdfcf6cf54de9f9b42af4ba05eed6870cb63abc5a03a14",\n      "official_path": "output/round29f-production/2025年07月N2听力.json",\n      "official_sha256": "bdfb974185c404d82c51046b5f352456b429528e55f49923317418e5e2027c0e",\n      "source_path": "input/source/2025年07月N2听力.mp3",\n      "source_sha256": "4dcf9bee9a78b400e02c74b45d22bbacd5cd2401057d989bcc88eeaa220f80de",\n      "pcm_path_from_report": "/Users/vicky/code/language/jp-learning-platform/output/round29g-shadow/normalized-audio/4dcf9bee9a78-h93_ylwy/pcm-s16le-mono-16000-v1.wav",\n      "pcm_sha256": "e89ba251d8eaebd58d87f57c405a8c40cc1d40a9b49b34c4898dd30789c2f4a3",\n      "total_samples": 43528533,\n      "run_id": "transcribe-2025年07月N2听力",\n      "total_subtitles": 480\n    },\n    "2024": {\n      "report_path": "reports/round29i_holdout/run-21a6o7m8/acoustic-shadow-report.json",\n      "report_sha256": "868a30f83dd343f0ea75194b606060a43356078398a38bc4374cddd4f87b8604",\n      "official_path": "output/jlpt-n2/2024年07月N2听力.json",\n      "official_sha256": "a141a472c2c9648ac9c662a21a391ded7aa303ae6142a66a0d68791041528638",\n      "source_path": "input/source/2024年07月N2听力.mp3",\n      "source_sha256": "dbc033e5fdceddec80ef0ccd89161fd9e18ade4e3e92b40a2f09740662c3eb74",\n      "pcm_path_from_report": "/Users/vicky/code/language/jp-learning-platform/reports/round29i_holdout/run-21a6o7m8/normalized-audio/dbc033e5fdce-emjqhy4k/pcm-s16le-mono-16000-v1.wav",\n      "pcm_sha256": "eb15ddb15764577182a35564de1aec9090db2bb3343d221008709c92c9fb3430",\n      "total_samples": 46169600,\n      "run_id": "transcribe-2024年07月N2听力",\n      "total_subtitles": 504\n    },\n    "2023": {\n      "report_path": "reports/round29j_holdout/run-lcwuygpf/acoustic-shadow-report.json",\n      "report_sha256": "eb2eb155f48129b1988552d04c1523bbd168eec79ad45f0bbaff245b1c93617a",\n      "official_path": "output/jlpt-n2/2023年07月N2听力.json",\n      "official_sha256": "5dcc19dbf49f0d29965e8eb2ed684a9690a0b347fc2bf085c8f23be19576496d",\n      "source_path": "input/source/2023年07月N2听力.mp3",\n      "source_sha256": "b170f04689e38099a17d055f8f58065f5268a920b968f68331daf9e84a3ec4fc",\n      "pcm_path_from_report": "/Users/vicky/code/language/jp-learning-platform/reports/round29j_holdout/run-lcwuygpf/normalized-audio/b170f04689e3-5lqlvco6/pcm-s16le-mono-16000-v1.wav",\n      "pcm_sha256": "1f5b93c66d200e1cc7a71622316a4ede982fed63270ebe4bb539e06ecbbb20e0",\n      "total_samples": 36072000,\n      "run_id": "transcribe-2023年07月N2听力",\n      "total_subtitles": 368\n    }\n  },\n  "strata": [\n    {\n      "stratum": "2025-BLOCKED",\n      "N": 284,\n      "n": 10,\n      "weight": 28.4\n    },\n    {\n      "stratum": "2025-ANALYZED",\n      "N": 196,\n      "n": 10,\n      "weight": 19.6\n    },\n    {\n      "stratum": "2024-BLOCKED",\n      "N": 304,\n      "n": 10,\n      "weight": 30.4\n    },\n    {\n      "stratum": "2024-ANALYZED",\n      "N": 200,\n      "n": 10,\n      "weight": 20.0\n    },\n    {\n      "stratum": "2023-BLOCKED",\n      "N": 264,\n      "n": 10,\n      "weight": 26.4\n    },\n    {\n      "stratum": "2023-ANALYZED",\n      "N": 104,\n      "n": 10,\n      "weight": 10.4\n    }\n  ],\n  "sample": [\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 27,\n        "text": "それから今日休んだ人凛さんですね",\n        "source_sentence_index": 26,\n        "start_char": 0,\n        "end_char": 17\n      },\n      "original_range_samples": [\n        2068496,\n        2132816\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-001"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 35,\n        "text": "そうなんですか？",\n        "source_sentence_index": 29,\n        "start_char": 0,\n        "end_char": 7\n      },\n      "original_range_samples": [\n        2576768,\n        2590208\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-002"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 129,\n        "text": "山本さんあのちょっと伺いたいんですけど",\n        "source_sentence_index": 117,\n        "start_char": 0,\n        "end_char": 20\n      },\n      "original_range_samples": [\n        11786256,\n        11850736\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-003"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 64,\n        "text": "すぐ取り掛かります。",\n        "source_sentence_index": 61,\n        "start_char": 0,\n        "end_char": 10\n      },\n      "original_range_samples": [\n        4772512,\n        4800528\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-004"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 80,\n        "text": "この雑誌では通常はお店で一番の人気料理の写真を撮らせてもらうんですが、",\n        "source_sentence_index": 75,\n        "start_char": 0,\n        "end_char": 35\n      },\n      "original_range_samples": [\n        6113776,\n        6207440\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-005"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 169,\n        "text": "今年度は4つの取り組み",\n        "source_sentence_index": 150,\n        "start_char": 0,\n        "end_char": 11\n      },\n      "original_range_samples": [\n        15950576,\n        15982224\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-006"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 227,\n        "text": "ああそれ友達がやってたでも私は送り返すのも面倒だなと思って",\n        "source_sentence_index": 210,\n        "start_char": 0,\n        "end_char": 29\n      },\n      "original_range_samples": [\n        19367360,\n        19471040\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-007"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 287,\n        "text": "木の家具は使っている間に傷がつくこともありますが傷はそこで暮らす人の歴史と言えます",\n        "source_sentence_index": 268,\n        "start_char": 0,\n        "end_char": 41\n      },\n      "original_range_samples": [\n        24609776,\n        24716512\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-008"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 414,\n        "text": "今日の会議でのプレゼン先輩が休みだから私がやらざるを得なくなって",\n        "source_sentence_index": 382,\n        "start_char": 0,\n        "end_char": 32\n      },\n      "original_range_samples": [\n        38237840,\n        38334400\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-009"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 391,\n        "text": "3 やっぱり経験がないといけないのか？",\n        "source_sentence_index": 359,\n        "start_char": 0,\n        "end_char": 18\n      },\n      "original_range_samples": [\n        36013440,\n        36066240\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-010"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 225,\n        "text": "体が床から浮きます",\n        "source_sentence_index": 201,\n        "start_char": 0,\n        "end_char": 9\n      },\n      "original_range_samples": [\n        21877456,\n        21920096\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-011"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 355,\n        "text": "1お粥だけは食べられてよかったね",\n        "source_sentence_index": 333,\n        "start_char": 0,\n        "end_char": 16\n      },\n      "original_range_samples": [\n        31035040,\n        31088464\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-012"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 321,\n        "text": "3 ぐっすり寝られない人の特徴",\n        "source_sentence_index": 300,\n        "start_char": 0,\n        "end_char": 15\n      },\n      "original_range_samples": [\n        27961600,\n        28010864\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-013"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 10,\n        "text": "そうですか？",\n        "source_sentence_index": 8,\n        "start_char": 0,\n        "end_char": 6\n      },\n      "original_range_samples": [\n        660000,\n        673040\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-014"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 122,\n        "text": "女の子はどうして学校へ行きたくないのですか？",\n        "source_sentence_index": 116,\n        "start_char": 0,\n        "end_char": 21\n      },\n      "original_range_samples": [\n        9583408,\n        9642496\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-015"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 135,\n        "text": "では、練習しましょう",\n        "source_sentence_index": 125,\n        "start_char": 0,\n        "end_char": 9\n      },\n      "original_range_samples": [\n        10471072,\n        10495024\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-016"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 93,\n        "text": "これパンフレット、地域の林業についての講義とか、",\n        "source_sentence_index": 83,\n        "start_char": 0,\n        "end_char": 24\n      },\n      "original_range_samples": [\n        8123840,\n        8193832\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-017"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 145,\n        "text": "こんなんじゃみんなに笑われちゃうよ",\n        "source_sentence_index": 135,\n        "start_char": 0,\n        "end_char": 17\n      },\n      "original_range_samples": [\n        11382416,\n        11418864\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-018"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 206,\n        "text": "どのくらいの年齢の方が多いんですか？",\n        "source_sentence_index": 196,\n        "start_char": 0,\n        "end_char": 17\n      },\n      "original_range_samples": [\n        16547696,\n        16583056\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-019"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 54,\n        "text": "はいわかりました",\n        "source_sentence_index": 52,\n        "start_char": 0,\n        "end_char": 8\n      },\n      "original_range_samples": [\n        3958512,\n        3979040\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-020"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 259,\n        "text": "ボールを正確に蹴る高い技術力や足の速さなどの高い身体能力はもちろん",\n        "source_sentence_index": 238,\n        "start_char": 11,\n        "end_char": 45\n      },\n      "original_range_samples": [\n        23006000,\n        23115280\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-021"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 273,\n        "text": "諦めることないよ",\n        "source_sentence_index": 244,\n        "start_char": 0,\n        "end_char": 8\n      },\n      "original_range_samples": [\n        26863392,\n        26884624\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-022"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 203,\n        "text": "それを友達に話したら紹介してくれたんです",\n        "source_sentence_index": 193,\n        "start_char": 0,\n        "end_char": 20\n      },\n      "original_range_samples": [\n        16391888,\n        16443408\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-023"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 356,\n        "text": "え、いいの?",\n        "source_sentence_index": 324,\n        "start_char": 0,\n        "end_char": 6\n      },\n      "original_range_samples": [\n        34837088,\n        34847488\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NO_CANDIDATES",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-024"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 53,\n        "text": "ありがとうでもやっぱりクレジットカードがないとこんな時本当不便だね",\n        "source_sentence_index": 47,\n        "start_char": 0,\n        "end_char": 33\n      },\n      "original_range_samples": [\n        3976640,\n        4056480\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-025"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 441,\n        "text": "うん試合は難しいね",\n        "source_sentence_index": 415,\n        "start_char": 0,\n        "end_char": 9\n      },\n      "original_range_samples": [\n        39221472,\n        39264832\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-026"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 23,\n        "text": "はいいいですよ",\n        "source_sentence_index": 22,\n        "start_char": 0,\n        "end_char": 7\n      },\n      "original_range_samples": [\n        1803632,\n        1819952\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-027"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 226,\n        "text": "背骨の骨と骨がつながっているところが少し伸びて1センチくらい背が伸びるんですよわー",\n        "source_sentence_index": 202,\n        "start_char": 0,\n        "end_char": 41\n      },\n      "original_range_samples": [\n        21920096,\n        22070800\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-028"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 390,\n        "text": "2 経験がなくてもいいんだね",\n        "source_sentence_index": 358,\n        "start_char": 0,\n        "end_char": 14\n      },\n      "original_range_samples": [\n        35933440,\n        35973584\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-029"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 155,\n        "text": "最も良いものは2番ですから",\n        "source_sentence_index": 145,\n        "start_char": 0,\n        "end_char": 13\n      },\n      "original_range_samples": [\n        12127552,\n        12171392\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-030"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 139,\n        "text": "どうしたの？",\n        "source_sentence_index": 129,\n        "start_char": 0,\n        "end_char": 5\n      },\n      "original_range_samples": [\n        11091232,\n        11110032\n      ],\n      "target_match_recommendation": true,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-031"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 342,\n        "text": "来週から1週間山川市で桜映画祭が行われます",\n        "source_sentence_index": 311,\n        "start_char": 0,\n        "end_char": 21\n      },\n      "original_range_samples": [\n        33723056,\n        33796656\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-032"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 154,\n        "text": "うーんそういうわけじゃないんだけど新しい着物は学生には高いからね",\n        "source_sentence_index": 137,\n        "start_char": 0,\n        "end_char": 32\n      },\n      "original_range_samples": [\n        14154512,\n        14257712\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-033"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 247,\n        "text": "校長が言いたいことは何ですか？",\n        "source_sentence_index": 220,\n        "start_char": 0,\n        "end_char": 14\n      },\n      "original_range_samples": [\n        24054432,\n        24094080\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-034"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 142,\n        "text": "1番",\n        "source_sentence_index": 136,\n        "start_char": 0,\n        "end_char": 2\n      },\n      "original_range_samples": [\n        11101456,\n        11112016\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-035"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 101,\n        "text": "女の学生はこの後まず何をしますか？",\n        "source_sentence_index": 96,\n        "start_char": 0,\n        "end_char": 16\n      },\n      "original_range_samples": [\n        7803216,\n        7854720\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-036"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 407,\n        "text": "1 佐藤さんも来てくれてよかったよ",\n        "source_sentence_index": 385,\n        "start_char": 0,\n        "end_char": 17\n      },\n      "original_range_samples": [\n        36561552,\n        36590544\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-037"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 333,\n        "text": "アナウンサーは何について話していますか?",\n        "source_sentence_index": 311,\n        "start_char": 0,\n        "end_char": 20\n      },\n      "original_range_samples": [\n        29075536,\n        29117760\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NO_CANDIDATES",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-038"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 148,\n        "text": "着物を似合ってるね",\n        "source_sentence_index": 132,\n        "start_char": 0,\n        "end_char": 9\n      },\n      "original_range_samples": [\n        13808720,\n        13830160\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-039"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 284,\n        "text": "通信販売の何についての調査ですか？",\n        "source_sentence_index": 259,\n        "start_char": 0,\n        "end_char": 16\n      },\n      "original_range_samples": [\n        25999376,\n        26047200\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-040"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 409,\n        "text": "だけど緊張のあまり食欲もないよ",\n        "source_sentence_index": 377,\n        "start_char": 0,\n        "end_char": 15\n      },\n      "original_range_samples": [\n        37748192,\n        37800800\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-041"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 504,\n        "text": "これで懲戒試験を終わります",\n        "source_sentence_index": 469,\n        "start_char": 0,\n        "end_char": 13\n      },\n      "original_range_samples": [\n        46106720,\n        46138720\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NO_CANDIDATES",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-042"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 332,\n        "text": "1 眼鏡を買う人へのアドバイス",\n        "source_sentence_index": 302,\n        "start_char": 0,\n        "end_char": 15\n      },\n      "original_range_samples": [\n        30498112,\n        30537584\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-043"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 81,\n        "text": "メンバーを見て誰にどの仕事を任せるか決めておいてもらえますか?",\n        "source_sentence_index": 77,\n        "start_char": 34,\n        "end_char": 65\n      },\n      "original_range_samples": [\n        6044072,\n        6108232\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-044"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 98,\n        "text": "あ記念品の納品は3時だったね",\n        "source_sentence_index": 91,\n        "start_char": 0,\n        "end_char": 14\n      },\n      "original_range_samples": [\n        7560480,\n        7617696\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-045"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 51,\n        "text": "えそうなんだ知らなかったもう一度ホームページ見てみる",\n        "source_sentence_index": 45,\n        "start_char": 0,\n        "end_char": 26\n      },\n      "original_range_samples": [\n        3780512,\n        3849632\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-046"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 232,\n        "text": "ラジオで女の人が自分の家で飼っている猫について話しています。",\n        "source_sentence_index": 220,\n        "start_char": 0,\n        "end_char": 30\n      },\n      "original_range_samples": [\n        18868016,\n        18954016\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-047"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 133,\n        "text": "そうなんですね、先週桜町のお祭りに行ったんですが、",\n        "source_sentence_index": 119,\n        "start_char": 0,\n        "end_char": 25\n      },\n      "original_range_samples": [\n        12094416,\n        12169784\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-048"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 304,\n        "text": "3歯の正しいケアの仕方",\n        "source_sentence_index": 278,\n        "start_char": 0,\n        "end_char": 11\n      },\n      "original_range_samples": [\n        27599040,\n        27701328\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-049"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 151,\n        "text": "そうなんだ研究の仕事とか",\n        "source_sentence_index": 145,\n        "start_char": 0,\n        "end_char": 12\n      },\n      "original_range_samples": [\n        11902624,\n        11937664\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-050"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-ANALYZED",\n      "identity": {\n        "index": 44,\n        "text": "当日のスタッフ用のスケジュール表",\n        "source_sentence_index": 43,\n        "start_char": 0,\n        "end_char": 16\n      },\n      "original_range_samples": [\n        3356384,\n        3394624\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "REVIEW_ONLY",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-051"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 294,\n        "text": "4タグを長く使う方法",\n        "source_sentence_index": 275,\n        "start_char": 0,\n        "end_char": 10\n      },\n      "original_range_samples": [\n        25370336,\n        25419776\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-052"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-BLOCKED",\n      "identity": {\n        "index": 147,\n        "text": "あ石川さん今日は食品メーカーの企業説明会に行くんだ",\n        "source_sentence_index": 141,\n        "start_char": 0,\n        "end_char": 25\n      },\n      "original_range_samples": [\n        11578736,\n        11647056\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-053"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 365,\n        "text": "じゃあそうしよう",\n        "source_sentence_index": 332,\n        "start_char": 0,\n        "end_char": 8\n      },\n      "original_range_samples": [\n        35378992,\n        35394496\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-054"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-ANALYZED",\n      "identity": {\n        "index": 178,\n        "text": "会",\n        "source_sentence_index": 158,\n        "start_char": 0,\n        "end_char": 1\n      },\n      "original_range_samples": [\n        16442464,\n        16452864\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-055"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 149,\n        "text": "よく着物を着てるけど着物って高いんだよね？",\n        "source_sentence_index": 133,\n        "start_char": 0,\n        "end_char": 20\n      },\n      "original_range_samples": [\n        13842896,\n        13896800\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-056"\n    },\n    {\n      "year": "2024",\n      "stratum": "2024-BLOCKED",\n      "identity": {\n        "index": 279,\n        "text": "10代から80代までの人に調査をしたところ",\n        "source_sentence_index": 255,\n        "start_char": 0,\n        "end_char": 21\n      },\n      "original_range_samples": [\n        25604512,\n        25654112\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": true,\n      "item_id": "R31A-057"\n    },\n    {\n      "year": "2023",\n      "stratum": "2023-BLOCKED",\n      "identity": {\n        "index": 90,\n        "text": "週末予定ある前林業について興味あるって言ってたけど、南町の林業センターで",\n        "source_sentence_index": 81,\n        "start_char": 0,\n        "end_char": 37\n      },\n      "original_range_samples": [\n        7883216,\n        8010352\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NOT_PERFORMED",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-058"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 243,\n        "text": "では、また続けます",\n        "source_sentence_index": 229,\n        "start_char": 0,\n        "end_char": 8\n      },\n      "original_range_samples": [\n        20775680,\n        20797744\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "MISSING_BOUNDARY_EVIDENCE",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-059"\n    },\n    {\n      "year": "2025",\n      "stratum": "2025-ANALYZED",\n      "identity": {\n        "index": 61,\n        "text": "当日配る資料の印刷は大丈夫かな",\n        "source_sentence_index": 58,\n        "start_char": 0,\n        "end_char": 15\n      },\n      "original_range_samples": [\n        4604192,\n        4640032\n      ],\n      "target_match_recommendation": false,\n      "ranking_status": "NO_CANDIDATES",\n      "contains_ascii_alnum": false,\n      "item_id": "R31A-060"\n    }\n  ],\n  "analysis": "stratified weighted cue-level descriptive estimate; positive and UNSURE bounds, no silent exclusion; 60 complete labels required; no model tuning or posthoc replacement",\n  "actions": "ABSTAIN; original exact PCM and contextual view only; no repair."\n}\n'
PLAN = json.loads(PLAN_JSON)
PLAN_SHA = hashlib.sha256(PLAN_JSON.encode("utf-8")).hexdigest()
RATE = 16000
FIELDS = ("index","text","source_sentence_index","start_char","end_char")
DIMENSIONS = {
    "boundary": {"title":"播放边界（只评估当前字幕）","options":{
        "NONE":"完整、无串音、时间范围正常","HEAD_TRUNCATED":"首部有效发音不完整",
        "TAIL_TRUNCATED":"尾部有效发音不完整","HEAD_CROSSTALK":"首部带入上一句发音",
        "TAIL_CROSSTALK":"尾部带入下一句发音","TIMING_MISMATCH":"明显时间错位 / 不对应当前语音",
        "OTHER":"其他播放边界问题","UNSURE":"无法判断"}},
    "segmentation": {"title":"语句切分 / 说话人（结合上下文）","options":{
        "NONE":"无需调整切分 / 说话人边界","SHOULD_MERGE_PREV":"应与上一条合并",
        "SHOULD_MERGE_NEXT":"应与下一条合并","SHOULD_SPLIT":"当前字幕应进一步拆分",
        "SPEAKER_SWITCH_WITHIN":"当前字幕内部有说话人切换未拆",
        "OTHER":"其他切分问题","UNSURE":"无法判断"}},
    "text": {"title":"字幕文本（必要时听上下文）","options":{
        "NONE":"没有明显文本错误","NUMBER_LABEL":"数字 / 编号标签误识别、漏失或位置错误",
        "ASR_WRONG":"文字识别错误","ASR_MISSING":"文字漏识别（非单纯音频裁剪）",
        "ASR_REPEAT":"文字重复 / 多识别（非原声真实重复）",
        "OTHER":"其他文字问题","UNSURE":"无法判断"}},
}

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def dump(path, obj):
    Path(path).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")

def digest_match(path, expected, purpose):
    require(path.is_file(), f"Missing {purpose}: {path}")
    require(sha(path)==expected, f"{purpose} SHA-256 mismatch: {path}")

def local_pcm(root, recorded, override):
    if override:
        return Path(override).expanduser().resolve()
    # Report used absolute path on project machine. Preserve relative repo path if moved.
    marker="/jp-learning-platform/"
    return root / recorded.split(marker,1)[1] if marker in recorded else Path(recorded)

def valid_wave(wf, samples):
    require((wf.getnchannels(),wf.getsampwidth(),wf.getframerate(),wf.getcomptype())==(1,2,RATE,"NONE"),"Expected 16kHz mono PCM16 WAV")
    require(wf.getnframes()==samples,"PCM frame count mismatch")

def clip(infile, dest, start, end, total):
    require(0<=start<end<=total,f"Invalid sample interval: {start}:{end}")
    with wave.open(str(infile),"rb") as wf:
        valid_wave(wf,total);wf.setpos(start);data=wf.readframes(end-start)
    require(len(data)==2*(end-start),"Short PCM read")
    with wave.open(str(dest),"wb") as out:
        out.setnchannels(1);out.setsampwidth(2);out.setframerate(RATE);out.writeframes(data)
    return {"samples":[start,end],"sha256":sha(dest),"pcm16_sha256":hashlib.sha256(data).hexdigest(),"file":dest.name}

def span(sub):
    return [round(sub[k]*RATE) for k in ("start_seconds","end_seconds")]

def validate_recording(root,year,override=None):
    info=PLAN["recordings"][year]
    report=root/info["report_path"];official=root/info["official_path"];source=root/info["source_path"]
    pcm=local_pcm(root,info["pcm_path_from_report"],override)
    digest_match(report,info["report_sha256"],"frozen shadow report")
    digest_match(official,info["official_sha256"],"official subtitle JSON")
    digest_match(source,info["source_sha256"],"source audio")
    digest_match(pcm,info["pcm_sha256"],"existing normalized WAV")
    with wave.open(str(pcm),"rb") as wf:valid_wave(wf,info["total_samples"])
    r,o=load(report),load(official)
    require(r["mode"]=="read-only-shadow" and r["run_id"]==o["run_id"]==info["run_id"],"Run ID or shadow mode differs")
    require(Path(o["source_path"])==Path(info["source_path"]),"Official source binding differs")
    require(r["pcm_input"]["source_sha256"]==info["source_sha256"] and r["pcm_input"]["pcm_file"]["sha256"]==info["pcm_sha256"],"Report PCM/source binding differs")
    rows=r["subtitles"];subs=o["subtitles"]
    require(len(rows)==len(subs)==info["total_subtitles"],"Population length differs")
    byid={x["identity"]["index"]:x for x in rows}
    require(len(byid)==len(rows) and len({x["index"] for x in subs})==len(subs),"Duplicate subtitle IDs")
    for sub in subs:
        rec=byid[sub["index"]]
        require(rec["automatic_action"]=="ABSTAIN","Non-shadow automatic action")
        require(all(rec["identity"][k]==sub[k] for k in FIELDS),"Subtitle identity differs")
        require(all(rec["subtitle_time_range"][k]==sub[k] for k in ("start_seconds","end_seconds")),"Subtitle time differs")
        require(0<=span(sub)[0]<span(sub)[1]<=info["total_samples"],"Invalid official time range")
    for p in (x for x in PLAN["sample"] if x["year"]==year):
        rec=byid[p["identity"]["index"]]
        require(rec["identity"]==p["identity"] and rec["status"]==p["stratum"].split("-",1)[1],"Frozen selection differs")
        require([round(rec["subtitle_time_range"][k]*RATE) for k in ("start_seconds","end_seconds")]==p["original_range_samples"],"Frozen sample interval differs")
    return {"info":info,"subs":subs,"byindex":{s["index"]:i for i,s in enumerate(subs)},
        "pcm":pcm,"official":official,"source":source,"report":report}

def make_review(root,outroot,overrides):
    inputs={year:validate_recording(root,year,overrides.get(year)) for year in PLAN["recordings"]}
    # All inputs verified before producing any review output.
    outroot.mkdir(parents=True,exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix="blind-",dir=outroot))
    key={"schema":"round31a-review-key-v1","plan_sha256":PLAN_SHA,"automatic_action":"ABSTAIN","items":[]}
    public=[]
    for p in PLAN["sample"]:
        iid=p["item_id"]; d=inputs[p["year"]]; i=d["byindex"][p["identity"]["index"]]
        ss=d["subs"]; sub=ss[i]; prev=ss[i-1] if i else None; nex=ss[i+1] if i+1<len(ss) else None
        start,end=p["original_range_samples"]; total=d["info"]["total_samples"]
        # Context includes at least 2 seconds each side where available, and up to 8 seconds each side.
        prev_start=span(prev)[0] if prev else start-2*RATE
        next_end=span(nex)[1] if nex else end+2*RATE
        left=max(0,start-8*RATE,min(prev_start,start-2*RATE))
        right=min(total,end+8*RATE,max(next_end,end+2*RATE))
        folder=out/"audio";folder.mkdir(exist_ok=True)
        original=clip(d["pcm"],folder/f"{iid}-original.wav",start,end,total)
        context=clip(d["pcm"],folder/f"{iid}-context.wav",left,right,total)
        key["items"].append({**p,"original":original,"context":context})
        public.append({"item_id":iid,"text":sub["text"],
          "previous_text":prev["text"] if prev else None,"next_text":nex["text"] if nex else None,
          "original":original["file"],"context":context["file"],
          "original_sha256":original["sha256"],"context_sha256":context["sha256"],
          "context_offset_start_seconds":(start-left)/RATE,"context_offset_end_seconds":(end-left)/RATE})
    # Verify inputs again; no output from this process to production paths.
    for d in inputs.values():
        for field,sha_field in (("report","report_sha256"),("official","official_sha256"),("source","source_sha256"),("pcm","pcm_sha256")):
            digest_match(d[field],d["info"][sha_field],field)
    dump(out/"round31a_review_key.json",key)
    (out/"review.html").write_text(render_html(public),encoding="utf-8")
    print(f"Prepared {len(public)} original cues. No ASR/CTC/MFA/VAD inference; no production changes.")
    print(f'open "{out/"review.html"}"')
    print("Review only the webpage; do not inspect review-key before completion.")
    print(f'Summarize: python "{Path(__file__).resolve()}" summarize --run "{out}" --results ~/Downloads/round31a_defect_review_results.json')
    return out

def render_html(public):
    data=json.dumps({"plan_sha256":PLAN_SHA,"items":public,"dimensions":DIMENSIONS},ensure_ascii=False).replace("</","<\\/")
    return HTML.replace("__PUBLIC_DATA__",data)

HTML = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Round 31A · 字幕质量盲听</title>
<style>
:root{font:16px/1.55 system-ui,-apple-system,BlinkMacSystemFont,"Noto Sans",sans-serif;color:#16252f;background:#f6f8fa}
*{box-sizing:border-box}body{max-width:920px;margin:0 auto;padding:20px}
header{background:#fff;padding:16px 20px;border:1px solid #dbe2e6;border-radius:12px;margin-bottom:14px}
h1{font-size:22px;margin:0 0 6px}h2{font-size:19px;margin:10px 0}h3{font-size:16px;margin:4px 0}p{margin:7px 0}
#card{background:white;border:1px solid #dbe2e6;border-radius:12px;padding:20px}
.nav{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:12px 0}
button{padding:9px 14px;background:#125f69;color:#fff;border:0;border-radius:7px;font:inherit;cursor:pointer}
button.secondary{background:#edf2f4;color:#23343d;border:1px solid #d3dde1}button:disabled{opacity:.4;cursor:default}
audio{display:block;width:100%;margin:6px 0 10px}fieldset{border:1px solid #d7e0e4;border-radius:8px;margin:16px 0;padding:12px}
legend{font-weight:650;color:#17464e}.opts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:5px}
label.opt{display:flex;align-items:flex-start;gap:7px;padding:5px 7px;cursor:pointer;border-radius:5px}label.opt:hover{background:#edf6f7}
input[type=checkbox]{width:19px;height:19px;flex:none;margin:3px 0}textarea{width:100%;font:inherit;padding:8px;border:1px solid #cdd8dd;border-radius:6px}
.small{font-size:13px;color:#52646c}.cue{font-size:20px;font-weight:600;line-height:1.5}.neighbor{background:#f4f7f8;padding:10px;border-radius:7px}
progress{width:100%;height:12px;margin:6px 0}.status{font-size:14px;color:#125f69;min-height:21px}
@media(max-width:650px){body{padding:12px}#card{padding:14px}.opts{grid-template-columns:1fr}}
</style></head>
<body><header><h1>Round 31A · 正式字幕质量盲听</h1><p>只评估现有字幕，不和新候选比较。先听当前字幕原始片段；分句、说话人及文本问题需要时再听上下文。不要把仅有数字、两人正常交替或真实语音重复本身标为错误。</p>
<p class="small">三个维度每个至少选择一项。可多选问题；“无问题”和“无法判断”与同维度其他选项互斥。不能确定就选无法判断；发现已确认的问题可以选择并备注其他不确定点。不要查看审核 key 或报告。</p>
<progress id="progress" max="60" value="0"></progress><p id="count"></p><div class="nav"><button id="back" class="secondary">上一条</button><button id="next">下一条</button><button id="pending" class="secondary">跳到未完成</button><button id="partial" class="secondary">保存进度 JSON</button><button id="finish">导出完整结果</button><label class="small">恢复进度 <input id="restore" type="file" accept=".json,application/json"></label></div>
<p class="status" id="status" role="status"></p></header>
<main id="card"></main><p class="small">下载失败时，请使用下方备用文本复制保存 JSON。建议每完成 10–20 条导出一次进度，浏览器本地存储仅作为辅助。</p><textarea id="output" rows="5" readonly aria-label="备用导出文本"></textarea>
<script id="data" type="application/json">__PUBLIC_DATA__</script>
<script>
const D=JSON.parse(document.getElementById("data").textContent);
const fields=Object.keys(D.dimensions), $=id=>document.getElementById(id);
const esc=x=>String(x??"（无）").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const storage="round31a-"+D.plan_sha256;
let records={},pos=0;
try{records=JSON.parse(localStorage.getItem(storage)||"{}")}catch(e){}
function validChoice(field,val){return Array.isArray(val)&&val.length>0&&new Set(val).size===val.length&&val.every(x=>Object.hasOwn(D.dimensions[field].options,x))&&(!val.some(x=>["NONE","UNSURE"].includes(x))||val.length===1)}
function complete(i){let r=records[i.item_id];return !!r&&fields.every(f=>validChoice(f,r[f]))}
function save(){try{localStorage.setItem(storage,JSON.stringify(records))}catch(e){}update()}
function update(){const n=D.items.filter(complete).length;$("progress").value=n;$("progress").max=D.items.length;$("count").textContent="已完成 "+n+" / "+D.items.length+" · 当前 "+(pos+1);$("finish").disabled=n!==D.items.length;$("back").disabled=pos===0;$("next").disabled=pos===D.items.length-1}
function render(){
 const i=D.items[pos], r=records[i.item_id]||{};
 $("card").innerHTML='<div class="small">'+(pos+1)+' / '+D.items.length+' · '+esc(i.item_id)+'</div><div class="cue">'+esc(i.text)+'</div><h3>当前字幕原始音频</h3><audio controls preload="none" src="audio/'+esc(i.original)+'"></audio><div class="neighbor"><div class="small">上一条：'+esc(i.previous_text)+'</div><div class="small">下一条：'+esc(i.next_text)+'</div><h3>连续上下文（按需复核）</h3><p class="small">当前字幕位于上下文 '+i.context_offset_start_seconds.toFixed(2)+' – '+i.context_offset_end_seconds.toFixed(2)+' 秒。外沿是辅助听音窗口，不是字幕边界。</p><audio controls preload="none" src="audio/'+esc(i.context)+'"></audio></div>'+
 fields.map(f=>'<fieldset><legend>'+esc(D.dimensions[f].title)+'</legend><div class="opts">'+Object.entries(D.dimensions[f].options).map(([code,label])=>'<label class="opt"><input type="checkbox" data-field="'+f+'" value="'+code+'" '+((r[f]||[]).includes(code)?"checked":"")+'>'+esc(label)+'</label>').join("")+'</div></fieldset>').join("")+
 '<label for="note">备注（可选；说明具体部位、词或不确定原因）</label><textarea id="note" rows="2">'+esc(r.note||"")+'</textarea><div class="nav"><button id="cardNext">保存并下一条</button></div>';
 $("card").querySelectorAll("audio").forEach(a=>a.addEventListener("play",()=>{$("card").querySelectorAll("audio").forEach(b=>{if(a!==b)b.pause()})}));
 $("card").querySelectorAll("input[data-field]").forEach(el=>el.addEventListener("change",()=>{const others=[...$("card").querySelectorAll('input[data-field="'+el.dataset.field+'"]')];if(el.checked){if(["NONE","UNSURE"].includes(el.value))others.filter(x=>x!==el).forEach(x=>x.checked=false);else others.filter(x=>["NONE","UNSURE"].includes(x.value)).forEach(x=>x.checked=false)}const rec=records[i.item_id]??={};rec[el.dataset.field]=others.filter(x=>x.checked).map(x=>x.value);save()}));
 $("note").addEventListener("input",()=>{(records[i.item_id]??={}).note=$("note").value;save()});
 $("cardNext").onclick=()=>{if(!complete(i)){$("status").textContent="当前条目尚未完成三个维度。";return}move(1)};
 update();
}
function move(d){pos=Math.min(D.items.length-1,Math.max(0,pos+d));render();window.scrollTo({top:0,behavior:"instant"})}
$("back").onclick=()=>move(-1);$("next").onclick=()=>move(1);
$("pending").onclick=()=>{const n=D.items.findIndex(i=>!complete(i));if(n>=0){pos=n;render()}};
function payload(full){return {schema:"round31a-defect-review-results-v1",plan_sha256:D.plan_sha256,complete:full,reviewed_at:new Date().toISOString(),reviewer_count:1,items:D.items.filter(i=>records[i.item_id]).map(i=>({item_id:i.item_id,original_sha256:i.original_sha256,context_sha256:i.context_sha256,...records[i.item_id]}))}}
function download(full){const object=payload(full),text=JSON.stringify(object,null,2);$("output").value=text;const a=document.createElement("a"),u=URL.createObjectURL(new Blob([text],{type:"application/json"}));a.href=u;a.download=full?"round31a_defect_review_results.json":"round31a_defect_review_progress.json";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),5000);$("status").textContent="已生成 JSON 并请求下载；如果下载失败，可复制页面底部备用文本。"}
$("partial").onclick=()=>download(false);$("finish").onclick=()=>{if(D.items.every(complete))download(true)};
$("restore").onchange=async()=>{try{const file=$("restore").files[0];if(!file)return;const p=JSON.parse(await file.text()),recovered={};if(p.schema!=="round31a-defect-review-results-v1"||p.plan_sha256!==D.plan_sha256||!Array.isArray(p.items))throw Error("抽样版本不一致");for(const r of p.items){const i=D.items.find(x=>x.item_id===r.item_id);if(!i||r.original_sha256!==i.original_sha256||r.context_sha256!==i.context_sha256||recovered[r.item_id])throw Error("音频身份不一致或重复条目");const newr={};for(const f of fields){if(r[f]&&r[f].length){if(!validChoice(f,r[f]))throw Error("标签格式错误");newr[f]=r[f]}}if(typeof r.note==="string")newr.note=r.note;recovered[r.item_id]=newr;}records=recovered;save();render();$("status").textContent="进度已恢复。"}catch(e){$("status").textContent="恢复失败："+e.message}};
const first=D.items.findIndex(i=>!complete(i));if(first>=0)pos=first;render();
</script></body></html>
"""

def check_labels(row):
    for f,spec in DIMENSIONS.items():
        v=row.get(f)
        require(isinstance(v,list) and len(v)>0 and all(isinstance(x,str) for x in v),f"{row['item_id']}: missing {f}")
        require(len(set(v))==len(v) and set(v)<=set(spec["options"]),f"{row['item_id']}: invalid labels")
        require(not(set(v)&{"NONE","UNSURE"}) or len(v)==1,f"{row['item_id']}: contradictory labels")

def summarize(run, result_path, verify_audio=True):
    key=load(run/"round31a_review_key.json"); review=load(result_path)
    require(key["schema"]=="round31a-review-key-v1" and review["schema"]=="round31a-defect-review-results-v1","Schema mismatch")
    require(key["plan_sha256"]==review["plan_sha256"]==PLAN_SHA and review.get("complete") is True,"Wrong plan or incomplete review")
    require(review.get("reviewer_count")==1,"Unexpected reviewer count")
    planned={p["item_id"]:p for p in PLAN["sample"]}
    keys={p["item_id"]:p for p in key["items"]}; reviews={p["item_id"]:p for p in review["items"]}
    require(len(keys)==len(key["items"])==len(reviews)==len(review["items"])==len(planned) and set(keys)==set(reviews)==set(planned),"Missing/duplicate/unexpected review IDs")
    weights={s["stratum"]:s["weight"] for s in PLAN["strata"]};N=PLAN["population"]; metrics=defaultdict(lambda:{"positive":0,"uncertain":0,"weighted_positive":0.,"weighted_uncertain":0.})
    strata=defaultdict(Counter); reviewed=[]
    def add(name,state,w):
        m=metrics[name]
        if state=="YES":m["positive"]+=1;m["weighted_positive"]+=w
        elif state=="UNSURE":m["uncertain"]+=1;m["weighted_uncertain"]+=w
    def dim_state(labels):
        return "UNSURE" if labels==["UNSURE"] else "NO" if labels==["NONE"] else "YES"
    for iid,p in planned.items():
        k,r=keys[iid],reviews[iid]
        require(all(k.get(q)==v for q,v in p.items()),f"Frozen identity mismatch: {iid}")
        for side in ("original","context"):
            c=k[side]
            require(r[side+"_sha256"]==c["sha256"],f"Review audio binding mismatch: {iid}")
            if verify_audio:digest_match(run/"audio"/c["file"],c["sha256"],side)
        require(k["original"]["samples"]==p["original_range_samples"],f"Original sample range changed: {iid}")
        check_labels(r);w=weights[p["stratum"]]
        states={f:dim_state(r[f]) for f in DIMENSIONS}
        overall="YES" if "YES" in states.values() else "UNSURE" if "UNSURE" in states.values() else "NO"
        add("any_defect",overall,w);strata[p["stratum"]]["any_"+overall]+=1
        for f,state in states.items():
            add(f,state,w);strata[p["stratum"]][f+"_"+state]+=1
            for code in DIMENSIONS[f]["options"]:
                if code in ("UNSURE","NONE"):continue
                add(f+"."+code,"UNSURE" if state=="UNSURE" else "YES" if code in r[f] else "NO",w)
        reviewed.append({"item_id":iid,"year":p["year"],"stratum":p["stratum"],"identity":p["identity"],"target_match_recommendation":p["target_match_recommendation"],"ranking_status":p["ranking_status"],"weight":w,"labels":{f:r[f] for f in DIMENSIONS},"note":r.get("note","")})
    for m in metrics.values():
        m["known_positive_rate"]=round(m["weighted_positive"]/N,6)
        m["possible_if_all_uncertain_positive_rate"]=round((m["weighted_positive"]+m["weighted_uncertain"])/N,6)
        m["weighted_positive"]=round(m["weighted_positive"],6);m["weighted_uncertain"]=round(m["weighted_uncertain"],6)
    any_positive=metrics["any_defect"]["weighted_positive"]
    shares={f:(round(metrics[f]["weighted_positive"]/any_positive,6) if any_positive else None)
      for f in ("boundary","segmentation","text","text.NUMBER_LABEL","boundary.TIMING_MISMATCH")}
    capacity={}
    for status in ("BLOCKED","ANALYZED"):
        rs=[r for r in reviewed if r["stratum"].endswith("-"+status)]
        por=sum(r["weight"] for r in rs if dim_state(r["labels"]["boundary"])=="YES")
        unsure=sum(r["weight"] for r in rs if dim_state(r["labels"]["boundary"])=="UNSURE")
        denominator=sum(r["weight"] for r in rs)
        capacity[status]={"population":round(denominator,6),"sample_count":len(rs),
          "definite_boundary_defect_sample_count":sum(dim_state(r["labels"]["boundary"])=="YES" for r in rs),
          "weighted_definite_boundary_defect_count":round(por,6),
          "weighted_uncertain_boundary_count":round(unsure,6),
          "weighted_definite_boundary_rate":round(por/denominator,6) if denominator else None}
    report={"schema":"round31a-defect-audit-summary-v1","plan_sha256":PLAN_SHA,
      "population":N,"sample_count":len(planned),"reviewer_count":1,
      "results_file_sha256":sha(result_path),"review_key_sha256":sha(run/"round31a_review_key.json"),
      "strata":[{**s,"review_counts":dict(strata[s["stratum"]])} for s in PLAN["strata"]],
      "metrics":dict(metrics),"confirmed_positive_defect_shares_nonexclusive":shares,
      "observer_coverage_vs_confirmed_boundary_defects":capacity,"reviewed_items":reviewed,
      "automatic_action":"ABSTAIN",
      "interpretation":["Weighted known positive rates use sum(N_h/n_h * positives_h) / 1352. Possible upper bound only treats unsure as positive, not a statistical CI.",
      "Single reviewer, 60-cue sample, recording-cluster and sampling uncertainty remain; overlapping categories are never summed.",
      "Confirmed-positive defect shares divide weighted definite membership in each category by weighted any definite defect; categories overlap and shares are descriptive only.",
      "Observer coverage versus confirmed boundary defects describes status, not repairability or method recall.",
      "Subtitle quality issue descriptions are not causal attribution to Whisper/WhisperX.",
      "Earlier candidate audit is separate; this study audits original subtitles and cannot estimate repair precision or recall across all defects."]}
    out=run/"round31a_defect_audit_summary.json";dump(out,report)
    print(f"Complete {len(planned)} review items; population {N}. Weighted descriptive rates:")
    for f in ("any_defect","boundary","segmentation","text","text.NUMBER_LABEL","boundary.TIMING_MISMATCH"):
        m=metrics[f];print(f"  {f}: {m['positive']}/{len(planned)} sample positives; weighted {100*m['known_positive_rate']:.2f}% – {100*m['possible_if_all_uncertain_positive_rate']:.2f}% (uncertainty only)")
    print(f"Summary: {out}")
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    subs=p.add_subparsers(dest="command",required=True)
    pre=subs.add_parser("prepare",help="verify existing sources and create randomized original-only review")
    pre.add_argument("--repo",type=Path,default=Path.cwd());pre.add_argument("--output",type=Path,default=Path("reports/round31a_defect_audit"))
    for y in PLAN["recordings"]:pre.add_argument("--pcm-"+y,type=Path)
    summ=subs.add_parser("summarize",help="validate full review and generate weighted rates")
    summ.add_argument("--run",type=Path,required=True);summ.add_argument("--results",type=Path,required=True)
    subs.add_parser("protocol",help="print preregistered non-unblinding protocol and strata")
    a=p.parse_args()
    try:
        if a.command=="prepare":
            root=a.repo.expanduser().resolve();out=a.output if a.output.is_absolute() else root/a.output;make_review(root,out,{y:getattr(a,"pcm_"+y) for y in PLAN["recordings"]})
        elif a.command=="summarize":summarize(a.run.expanduser(),a.results.expanduser())
        else:
            print(json.dumps({k:PLAN[k] for k in ("schema","seed","sampling","population","sample_count","strata","analysis","actions")}|{"plan_sha256":PLAN_SHA},ensure_ascii=False,indent=2))
    except (ValueError,KeyError,OSError,wave.Error) as e:
        print("ROUND31A_BLOCKED:",e,file=sys.stderr);return 1
    return 0
if __name__=="__main__":sys.exit(main())
