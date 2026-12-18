"""Round 23: Independent Candidate Audio CTC Completeness Discrimination Experiment.

Fixed candidate ranges from Round 22 human validation:
  A: 1909.210~1909.340 (130ms, first half of 1, truncated)
  B: 1909.370~1909.590 (220ms, second half of 1)
  AB: 1909.210~1909.590 (380ms, complete 1)
  Union: 1909.040~1909.520 (480ms, complete 1 from original 01)

Hypotheses:
  H0: empty (blank only)
  H1: 一 (kanji)
  H2: 一一 (doubled kanji, diagnostic)
  H3: いち (kana representation, diagnostic only)
"""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoTokenizer

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).parent
SOURCE = ROOT / "input/source/2015年12月N2听力.mp3"
SAMPLE_RATE = 16000

CANDIDATES = {
    "A": (1909.210, 1909.340),
    "B": (1909.370, 1909.590),
    "AB": (1909.210, 1909.590),
    "Union": (1909.040, 1909.520),
}

HYPOTHESES = {
    "H0": [],
    "H1": ["一"],
    "H2": ["一", "一"],
    "H3": ["い", "ち"],
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_tensor(t: torch.Tensor) -> str:
    return hashlib.sha256(t.numpy().tobytes()).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_waveform() -> np.ndarray:
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(SOURCE),
        "-f", "f32le", "-acodec", "pcm_f32le",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "pipe:1",
    ]
    raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def text_to_ids_strict(text: str, dictionary: dict) -> tuple[list[int], list[str]]:
    ids = []
    oov_chars = []
    for char in text:
        if char in (" ", "\u3000"):
            continue
        if char in dictionary:
            ids.append(dictionary[char])
        else:
            oov_chars.append(char)
    return ids, oov_chars


def sequence_log_probability(
    log_probs: torch.Tensor,
    target_ids: list[int],
    blank_id: int,
) -> float:
    if len(target_ids) == 0:
        log_probs_sum = log_probs[:, blank_id].sum()
        return log_probs_sum.item()

    T = log_probs.shape[0]
    log_probs_b = log_probs.unsqueeze(1)
    targets = torch.tensor([target_ids], dtype=torch.long)
    input_lengths = torch.tensor([T])
    target_lengths = torch.tensor([len(target_ids)])

    loss = F.ctc_loss(
        log_probs_b,
        targets,
        input_lengths,
        target_lengths,
        blank=blank_id,
        reduction="none",
        zero_infinity=False,
    )

    log_prob = -loss.item()
    if torch.isinf(loss) and loss.item() > 0:
        return float("-inf")
    return log_prob


def greedy_decode(log_probs: torch.Tensor, blank_id: int, tokenizer) -> str:
    pred_ids = log_probs.argmax(dim=-1).tolist()
    
    output = []
    prev = None
    for token_id in pred_ids:
        if token_id != blank_id and token_id != prev:
            output.append(token_id)
        prev = token_id if token_id != blank_id else prev
    
    decoded = tokenizer.decode(output, skip_special_tokens=True)
    return decoded


def run_experiment():
    print("Round 23: Independent Candidate Audio CTC Completeness Discrimination")
    print("")
    
    print("Loading CTC model...")
    from transformers import Wav2Vec2ForCTC, Wav2Vec2Tokenizer
    tokenizer = Wav2Vec2Tokenizer.from_pretrained("jonatasgrosman/wav2vec2-large-xlsr-53-japanese")
    model = Wav2Vec2ForCTC.from_pretrained("jonatasgrosman/wav2vec2-large-xlsr-53-japanese")
    model.eval()
    
    print("Loading audio...")
    waveform = load_waveform()
    print(f"  Total samples: {len(waveform)} ({len(waveform)/SAMPLE_RATE:.3f}s)")
    
    dictionary = tokenizer.get_vocab()
    blank_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 0
    
    target_chars = ["一", "い", "ち"]
    target_ids = {}
    for char in target_chars:
        if char not in dictionary:
            raise ValueError(f"OOV character: {char}")
        target_ids[char] = dictionary[char]
    
    print(f"\n  Token IDs:")
    for char, tid in target_ids.items():
        print(f"    {char}: {tid}")
    print(f"    blank: {blank_id}")
    
    results = {
        "experiment": "Round 23: Independent Candidate Audio CTC Completeness Discrimination",
        "sample": "030",
        "model": "jonatasgrosman/wav2vec2-large-xlsr-53-japanese",
        "candidates": {},
    }
    
    for cand_name, (start_time, end_time) in CANDIDATES.items():
        print(f"\nProcessing candidate {cand_name}: {start_time:.3f} ~ {end_time:.3f}s")
        
        start_sample = round(start_time * SAMPLE_RATE)
        end_sample = round(end_time * SAMPLE_RATE)
        
        assert 0 <= start_sample < end_sample <= len(waveform), \
            f"Invalid sample range for {cand_name}"
        
        segment = waveform[start_sample:end_sample]
        duration = end_time - start_time
        num_samples = len(segment)
        
        pcm_sha256 = sha256_bytes(segment.tobytes())
        
        print(f"  Samples: {num_samples} ({duration*1000:.0f}ms)")
        print(f"  PCM SHA256: {pcm_sha256[:16]}...")
        
        input_tensor = torch.from_numpy(segment).unsqueeze(0)
        
        with torch.no_grad():
            outputs = model(input_tensor)
            logits = outputs.logits
        
        emission = logits
        log_probs = F.log_softmax(emission.squeeze(0), dim=-1)
        
        emission_shape = list(emission.shape)
        emission_sha256 = sha256_tensor(emission.squeeze(0))
        
        print(f"  Emission shape: {emission_shape}")
        print(f"  Emission SHA256: {emission_sha256[:16]}...")
        
        greedy_ids = greedy_decode(log_probs, blank_id, tokenizer)
        greedy_text = greedy_ids
        print(f"  Greedy decode: {greedy_text}")
        
        max_ichi_prob = 0.0
        max_ichi_frame = -1
        for i in range(log_probs.shape[0]):
            prob = log_probs[i, target_ids["一"]].item()
            if prob > max_ichi_prob:
                max_ichi_prob = prob
                max_ichi_frame = i
        
        blank_probs = log_probs[:, blank_id]
        blank_max = blank_probs.max().item()
        blank_mean = blank_probs.mean().item()
        blank_min = blank_probs.min().item()
        
        print(f"  一 max prob: {max_ichi_prob:.6f} @ frame {max_ichi_frame}")
        print(f"  Blank probs: max={blank_max:.6f}, mean={blank_mean:.6f}, min={blank_min:.6f}")
        
        cand_results = {
            "start_time": start_time,
            "end_time": end_time,
            "duration": duration,
            "num_samples": num_samples,
            "pcm_sha256": pcm_sha256,
            "emission_shape": emission_shape,
            "emission_sha256": emission_sha256,
            "greedy_decode": greedy_text,
            "ichi_max_prob": max_ichi_prob,
            "ichi_max_frame": max_ichi_frame,
            "blank_probs": {
                "max": blank_max,
                "mean": blank_mean,
                "min": blank_min,
            },
            "hypotheses": {},
        }
        
        for hyp_name, hyp_chars in HYPOTHESES.items():
            hyp_text = "".join(hyp_chars)
            
            if len(hyp_chars) == 0:
                target_id_list = []
            else:
                target_id_list, oov = text_to_ids_strict(hyp_text, dictionary)
                if oov:
                    raise ValueError(f"OOV chars in {hyp_name}: {oov}")
            
            log_prob = sequence_log_probability(log_probs, target_id_list, blank_id)
            
            print(f"  {hyp_name} ({hyp_text or 'empty'}): log_prob = {log_prob:.4f}")
            
            cand_results["hypotheses"][hyp_name] = {
                "text": hyp_text,
                "target_ids": target_id_list,
                "log_prob": log_prob,
            }
        
        results["candidates"][cand_name] = cand_results
    
    results["comparisons"] = {}
    
    for cand_name in CANDIDATES:
        h0 = results["candidates"][cand_name]["hypotheses"]["H0"]["log_prob"]
        h1 = results["candidates"][cand_name]["hypotheses"]["H1"]["log_prob"]
        h2 = results["candidates"][cand_name]["hypotheses"]["H2"]["log_prob"]
        h3 = results["candidates"][cand_name]["hypotheses"]["H3"]["log_prob"]
        
        results["comparisons"][cand_name] = {
            "H1_minus_H0": h1 - h0,
            "H1_minus_H2": h1 - h2,
        }
    
    print("\n" + "="*60)
    print("Summary:")
    print("="*60)
    print(f"{'Candidate':<10} {'Duration':<10} {'H1-H0':<12} {'H1-H2':<12}")
    print("-"*60)
    for cand_name in CANDIDATES:
        duration = results["candidates"][cand_name]["duration"] * 1000
        h1_h0 = results["comparisons"][cand_name]["H1_minus_H0"]
        h1_h2 = results["comparisons"][cand_name]["H1_minus_H2"]
        print(f"{cand_name:<10} {duration:>6.0f}ms     {h1_h0:>10.4f}   {h1_h2:>10.4f}")
    
    print("\n" + "="*60)
    print("Analysis:")
    print("="*60)
    
    ab_score = results["comparisons"]["AB"]["H1_minus_H0"]
    union_score = results["comparisons"]["Union"]["H1_minus_H0"]
    a_score = results["comparisons"]["A"]["H1_minus_H0"]
    b_score = results["comparisons"]["B"]["H1_minus_H0"]
    
    print(f"Complete candidates (AB, Union): {ab_score:.4f}, {union_score:.4f}")
    print(f"Truncated candidates (A, B): {a_score:.4f}, {b_score:.4f}")
    
    complete_avg = (ab_score + union_score) / 2
    truncated_avg = (a_score + b_score) / 2
    
    score_diff = complete_avg - truncated_avg
    
    print(f"\nScore difference: {score_diff:.4f}")
    
    if abs(score_diff) < 1.0:
        print("\nConclusion: CTC sequence scores insufficient to independently judge pronunciation completeness.")
        results["conclusion"] = "CTC序列评分不足以独立判断发音完整性"
    else:
        print("\nConclusion: Stable score difference observed between complete and truncated candidates.")
        results["conclusion"] = "观察到完整与截断候选之间的稳定评分差异"
    
    results["score_comparison"] = {
        "complete_candidates": {
            "AB": ab_score,
            "Union": union_score,
            "average": complete_avg,
        },
        "truncated_candidates": {
            "A": a_score,
            "B": b_score,
            "average": truncated_avg,
        },
        "difference": score_diff,
    }
    
    with open(OUT / "results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    
    print(f"\nResults saved to {OUT}/results.json")


if __name__ == "__main__":
    run_experiment()