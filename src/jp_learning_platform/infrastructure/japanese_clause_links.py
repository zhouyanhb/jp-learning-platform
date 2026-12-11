"""Local links between a clause ending and its attached continuation."""

import re
from functools import lru_cache


def paired_alternative_offsets(text, tokens):
    """Protect plain-form Aか Bか under a shared following predicate.

    Require the dependency between both alternatives and a later governor;
    two consecutive matrix questions, especially polite ones, are not enough.
    """
    by_start = {t.start: t for t in tokens}
    markers = [t for t in tokens if text[t.start:t.end] == 'か'
               and t.relation == 'mark' and t.part_of_speech == 'PART']
    offsets = set()
    for first, second in zip(markers, markers[1:]):
        left, right = by_start.get(first.head_start), by_start.get(second.head_start)
        ancestors, seen = set(), set()
        current = right
        while current and current.start not in seen:
            seen.add(current.start)
            ancestors.add(current.start)
            current = by_start.get(current.head_start)
        if not (left and right and left.head_start in ancestors
                and left.relation in {'advcl', 'conj'}
                and right.relation in {'acl', 'advcl', 'ccomp', 'csubj'}
                and right.head_start >= second.end):
            continue
        if any(c in text[first.end:second.start] for c in '。！？!?'):
            continue
        if any(t.head_start == left.start and t.relation in {'aux', 'cop'}
               and text[t.start:t.end] in {'ます', 'まし', 'です', 'でし'} for t in tokens):
            continue
        offsets.add(first.end)
        offsets.add(second.end)
    return frozenset(offsets)


@lru_cache(maxsize=256)
def attached_clause_ending_offsets(text: str) -> frozenset[int]:
    """Return compact-text offsets inside established ending constructions.

    Keep the scope at the ending and its attachment. The earlier quoted
    content and the clause after the connective have their own boundaries.
    """
    compact = "".join(text.split())
    endings = re.finditer(
        r"かな(?:あ|ぁ|ー)?と思(?:うんだけど|って)"
        r"|かもしれ(?:ない|ません)(?:けど|けれども?|ので)"
        r"|か(?:と思ったら|と[い言]うと|って[い言]うと)",
        compact,
    )
    return frozenset(
        offset for ending in endings for offset in range(ending.start() + 1, ending.end())
    )


def embedded_question_offsets(text, tokens, morphemes):
    """Find edges from an interrogative complement to its governing predicate."""
    if not tokens or "か" not in text:
        return frozenset()
    morphology = {}
    cursor = 0
    for morpheme in morphemes:
        if not morpheme.surface.strip():
            continue
        start = cursor + len(text[cursor:]) - len(text[cursor:].lstrip())
        if not text.startswith(morpheme.surface, start):
            return frozenset()
        cursor = start + len(morpheme.surface)
        morphology[start] = morpheme

    by_start = {token.start: token for token in tokens}
    offsets = set()
    for marker in tokens:
        if text[marker.start:marker.end] != "か" or marker.relation not in {"mark", "case"}:
            continue
        host = by_start.get(marker.head_start)
        if host is None:
            continue
        predicate = by_start.get(host.head_start)
        if predicate is None:
            continue

        # GiNZA can attach かどうか through the interrogative adverb.
        internal_edge = None
        if text[predicate.start:predicate.end] == "どう" and text[marker.end:].lstrip().startswith("どうか"):
            internal_edge = marker.end
            continue_marker = by_start.get(predicate.end)
            if continue_marker is None or text[continue_marker.start:continue_marker.end] != "か":
                continue
            marker = continue_marker
            host = predicate
            predicate = by_start.get(host.head_start)

        if (predicate is None or host.relation not in {"advcl", "ccomp", "obj", "csubj", "advmod"}
                or predicate.start < marker.end):
            continue
        governing_word = morphology.get(predicate.start)
        if governing_word is None:
            continue
        lemma = governing_word.normalized_form or governing_word.dictionary_form
        link = text[marker.end:predicate.start].strip()
        if (not link and lemma in {"分かる", "教える", "教わる", "確認"}
                or link == "と" and lemma == "思う"):
            offsets.add(marker.end)
            if internal_edge is not None:
                offsets.add(internal_edge)
    return frozenset(offsets)


def necessary_predicate_link_offsets(text, tokens, morphemes, *, protect_negative_continuation=False):
    """Protect confirmed auxiliary, quotative, nominal and polar-question links."""
    by_start = {token.start: token for token in tokens}
    following_morpheme = {}
    cursor = 0
    for morpheme in morphemes:
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
        if not morpheme.surface.strip():
            continue
        if not text.startswith(morpheme.surface, cursor):
            return frozenset()
        following_morpheme[cursor] = morpheme
        cursor += len(morpheme.surface)

    offsets = set()
    for marker in tokens:
        surface = text[marker.start:marker.end]
        if surface not in {"て", "で", "と", "って", "か", "いう", "言う", "が", "も", "の"}:
            continue
        next_start = marker.end + len(text[marker.end:]) - len(text[marker.end:].lstrip())
        following = by_start.get(next_start)
        host = by_start.get(marker.head_start)
        if following is None or host is None:
            continue
        if surface == "の":
            if (marker.relation == "mark" and host.relation == "advcl"
                    and text[following.start:following.end] == "で"
                    and following.relation == "fixed" and following.head_start == marker.start):
                offsets.add(marker.end)
            continue
        if surface in {"いう", "言う"}:
            if following.part_of_speech not in {"NOUN", "PROPN"}:
                continue
            if marker.relation == "acl" and marker.head_start == following.start:
                if any(token.relation == "case" and token.end == marker.start
                       and text[token.start:token.end] in {"と", "って"} for token in tokens):
                    offsets.add(marker.end)
            elif (marker.relation == "fixed" and host.relation == "case"
                  and host.end == marker.start and text[host.start:host.end] in {"と", "って"}):
                modifier = by_start.get(host.head_start)
                if modifier is not None and modifier.relation == "nmod" and modifier.head_start == following.start:
                    offsets.add(marker.end)
            continue
        if surface in {"が", "も"}:
            verb = following_morpheme.get(next_start)
            if (text[host.start:host.end] in {"こと", "事"} and host.end == marker.start
                    and verb is not None and verb.normalized_form == "出来る"
                    and ((marker.relation == "fixed" and host.relation == "compound"
                          and following.relation == "fixed" and following.head_start == host.start)
                         or (marker.relation == "case" and host.relation == "nsubj"
                             and host.head_start == following.start
                             and any(token.relation == "acl" and token.head_start == host.start
                                     for token in tokens)))):
                offsets.add(marker.end)
            continue
        if host.end > marker.start:
            continue
        if surface == "か":
            final_marker = by_start.get(following.end)
            if (marker.relation in {"mark", "case"}
                    and text[following.start:following.end] == "どう"
                    and host.head_start == following.start
                    and final_marker is not None
                    and text[final_marker.start:final_marker.end] == "か"
                    and final_marker.head_start == following.start):
                offsets.add(marker.end)
                offsets.add(following.end)
            continue

        morpheme = following_morpheme.get(next_start)
        if morpheme is None:
            continue
        if surface in {"て", "で"}:
            if (marker.relation == "mark" and following.relation == "fixed"
                    and following.head_start == marker.start
                    and morpheme.part_of_speech[:2] == ("動詞", "非自立可能")):
                offsets.add(marker.end)
            elif (
                protect_negative_continuation
                and surface == "で"
                and marker.relation == "mark"
                and host.relation == "advcl"
                and host.head_start == following.start
                and any(
                    token.end == marker.start and token.head_start == host.start
                    and token.relation == "aux" and text[token.start:token.end] == "ない"
                    for token in tokens
                )
                and morpheme.dictionary_form == "いく"
                and morpheme.part_of_speech[:2] == ("動詞", "非自立可能")
                and not any(
                    (token.head_start == following.start and token.relation in {"obl", "obj"})
                    or (token.relation == "case" and token.end <= marker.start
                        and text[token.start:token.end] == "へ"
                        and (destination := by_start.get(token.head_start)) is not None
                        and destination.head_start == host.start)
                    for token in tokens
                )
            ):
                # GiNZA can parse the negative predicate as a clause even
                # when kana-written いく continues it. A separate argument
                # of いく leaves the literal-motion reading available.
                offsets.add(marker.end)
        elif (marker.relation in {"case", "mark"}
                and host.relation in {"ccomp", "advcl"}
                and host.head_start == following.start
                and (morpheme.normalized_form in {"思う", "言う", "聞く", "考える", "感じる"}
                     # With a decision predicate, と tagged as mark can be conditional.
                     or (morpheme.normalized_form in {"決まる", "決める"}
                         and (surface == "って" or marker.relation == "case"
                              or host.relation == "ccomp")))):
            offsets.add(marker.end)
    return frozenset(offsets)
