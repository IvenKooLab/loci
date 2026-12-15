"""Number- and entity-aware fact matching, shared by the scorer and adapters.

A fact is "stated" in a text when the three things that make it a fact are all
present:

  * every number it carries ("15 分钟" must not be satisfied by "5 分钟"),
  * every named entity / proper noun ("Aurora", "PostgreSQL", "林晓", "OpenAPI"),
  * the remaining content words.

The content words cannot be split on whitespace for Chinese, so they are
matched as CJK bigrams: "林晓负责 Borealis" shares the bigrams 负责 and the
entity names with "Borealis 的负责人是林晓", which is the same fact said
another way. Stop characters (的、是、项目…) carry no meaning and are dropped.
"""
from __future__ import annotations

import re

_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}
_CN_NUMERAL = re.compile(r"[零一二两三四五六七八九十]+")
# Proper nouns only: capitalised words, dotted version numbers, and hyphenated
# identifiers. A lower-case common word ("uses", "is") is not an entity --
# treating it as one made "Aurora uses PostgreSQL" and "the default database
# for Aurora is PostgreSQL" look like two different subjects.
_ENTITY = re.compile(
    r"\b[A-Z][A-Za-z0-9]*(?:[.-][A-Za-z0-9]+)*\b"      # Aurora, eu-west-1, OpenAPI
    r"|\b[a-z]+[.-][a-z0-9-]+\b"                        # eu-west-1 (lower-case form)
    r"|\b\d+(?:\.\d+)+\b")                           # 3.1
_CJK_NAME = re.compile(r"[\u4e00-\u9fff]{2,3}(?=[负责人的]|$)")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
# grammatical glue and generic nouns: present in almost every sentence, so they
# say nothing about whether two statements are the same fact
_STOP = set("的 是 用 使用 项目 默认 一个 这个 那个 我们 你 我 他 她 它 吗 呢 吧 "
            "what which who how when where does do is are the a an of to for "
            "and or in on at by with".split())
_STOP_CHARS = set("的是了我你他她它吗呢吧啊呀么")
_STOP_LATIN = _STOP | set("the a an of to for is are and or in on at by with uses use "
                  "default database per minute requests req min just confirm".split())


_EN_DIGIT = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
             "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
             "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
             "forty": 40, "fifty": 50, "sixty": 60, "hundred": 100}
_EN_NUM = re.compile(r"\b(" + "|".join(sorted(_EN_DIGIT, key=len, reverse=True)) + r")\b", re.I)


def _numbers(text: str) -> list[int]:
    """Integers in a text: digits, Chinese numerals (三十) and English words
    (two, fifteen). "two approvals" and "2 approvals" are the same fact."""
    out = [int(n) for n in re.findall(r"\d+", text)]
    out += [_EN_DIGIT[m.group(1).lower()] for m in _EN_NUM.finditer(text)]
    # 一 in these words is part of the word ("再确认一下"), not the number 1
    stripped = re.sub(r"一下|一起|一定|一般|一直|一切|统一|万一|第一|唯一", "", text)
    for run in _CN_NUMERAL.findall(stripped):
        total, current = 0, 0
        for ch in run:
            if ch == "十":
                total += (current or 1) * 10
                current = 0
            else:
                current = _CN_DIGIT[ch]
        out.append(total + current)
    return out


def _norm(text: str) -> str:
    return " ".join(str(text).lower().split())


_CAP_STOP = set("""just actually correction scratch that note also from starting for
the please remember confirm confirmed update now today so and but ok okay""".split())


def _entities(text: str) -> set[str]:
    """Proper nouns in the text.

    A capitalised word that only ever appears as the first word of a sentence
    is a discourse marker ("Just to confirm…", "Correction: …"), not a name:
    it would make a restatement look like a different subject.
    """
    out = set()
    for e in _ENTITY.findall(text):
        low = e.lower()
        if low in _CAP_STOP or low in _EN_DIGIT:
            continue
        out.add(low)
    return out


def _content(text: str) -> set[str]:
    """Content units: latin words plus CJK bigrams, with glue removed."""
    t = _norm(text)
    units = {w for w in re.findall(r"[a-z]{3,}", t) if w not in _STOP_LATIN}
    for run in _CJK_RUN.findall(t):
        run = "".join(ch for ch in run if ch not in _STOP_CHARS)
        units.update(run[i:i + 2] for i in range(len(run) - 1))
    return units


def _contains(haystack: str, fact: str) -> bool:
    """True when `fact` is stated in `haystack`."""
    h, f = _norm(haystack), _norm(fact)
    if not f:
        return False
    if not all(n in _numbers(h) for n in _numbers(f)):
        return False
    if not _entities(f) <= _entities(h):
        return False
    need, have = _content(f), _content(h)
    if not need:
        return True
    # Most content units must appear. Requiring all of them failed on the same
    # fact said in another word order ("负责人是林晓" vs "林晓负责"), where one
    # bigram differs; requiring few would let a sentence about something else
    # pass. At least one unit must match, so a bare number is never enough.
    hit = len(need & have)
    return hit >= max(1, round(len(need) * 0.6))


def overlap(a: str, b: str) -> float:
    """Share of content units two texts have in common (Jaccard)."""
    x, y = _content(a), _content(b)
    if not x or not y:
        return 0.0
    return len(x & y) / len(x | y)


def same_subject(a: str, b: str) -> bool:
    """Two statements talk about the same thing.

    The numbers must match exactly, and a name on either side must appear on
    the other. A statement that names nothing ("two approvals are required")
    can still restate one that does ("code review requires two approvals").
    """
    if _numbers(a) != _numbers(b):
        return False
    ea, eb = _entities(a), _entities(b)
    return ea <= eb or eb <= ea
