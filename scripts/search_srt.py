#!/usr/bin/env python3
"""Search for specific Japanese text in existing SRT files."""
import sys
from pathlib import Path


def search_srt(srt_path: Path, search_terms: list[str]) -> list[dict]:
    """Search for terms in SRT file, return matches with context."""
    matches = []
    try:
        content = srt_path.read_text(encoding="utf-8")
    except Exception as e:
        return []
    
    lines = content.split("\n")
    current_entry = []
    entry_num = ""
    timestamp = ""
    
    for i, line in enumerate(lines):
        if line.strip().isdigit():
            entry_num = line.strip()
            current_entry = [line]
        elif "-->" in line:
            timestamp = line.strip()
            current_entry.append(line)
        elif line.strip() == "":
            if current_entry:
                text = " ".join(current_entry[2:])
                for term in search_terms:
                    if term in text:
                        matches.append({
                            "file": srt_path.name,
                            "entry": entry_num,
                            "timestamp": timestamp,
                            "text": text,
                            "matched_term": term,
                        })
            current_entry = []
            timestamp = ""
            entry_num = ""
        else:
            current_entry.append(line)
    
    return matches


def main():
    search_dir = Path("output/subtitles")
    if not search_dir.exists():
        print(f"Directory not found: {search_dir}")
        return 1
    
    search_terms = ["パンフレット", "地域の林業", "講義"]
    
    all_matches = []
    for srt_file in sorted(search_dir.glob("*.srt")):
        matches = search_srt(srt_file, search_terms)
        all_matches.extend(matches)
    
    if not all_matches:
        print("No matches found in any SRT file.")
        return 0
    
    print(f"Found {len(all_matches)} matches across SRT files:\n")
    for m in all_matches:
        print(f"[{m['file']}] Entry {m['entry']} @ {m['timestamp']}")
        print(f"  Matched: '{m['matched_term']}'")
        print(f"  Text: {m['text'][:100]}...")
        print()
    
    return 0


if __name__ == "__main__":
    sys.exit(main())