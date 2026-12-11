"""Conservative text anchors for explicitly labelled reference turns."""

import re
import unicodedata


def normalize_reference_text(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFKC", text)
        if unicodedata.category(char)[0] in "LMN"
    )


def reference_handoff_anchors(text: str) -> frozenset[tuple[str, str]]:
    """Unique two-sided contexts for adjacent explicitly different speakers.

    Text supplies evidence only at an existing ASR edge; these anchors do
    not replace the transcript or infer speaker identity from grammar.
    """
    labels = re.compile(r"^\s*([男女MF])\s*:")
    turns = []
    for line in unicodedata.normalize("NFKC", text).splitlines():
        label = labels.match(line)
        speaker = {"M": "男", "F": "女"}.get(label[1], label[1]) if label else None
        turns.append((speaker, normalize_reference_text(line[label.end():] if label else line)))
    full_text = "".join(body for _, body in turns)
    candidates = set()
    for (before, left), (after, right) in zip(turns, turns[1:]):
        if before and after and before != after and left and right:
            context = (left[-24:], right[:24])
            if full_text.count(''.join(context)) == 1:
                candidates.add(context)
    return frozenset(candidates)
