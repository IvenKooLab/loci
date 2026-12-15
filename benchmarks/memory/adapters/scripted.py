"""A scripted stand-in for the extractor. NOT a model.

The replay track must not depend on an LLM, so the "noticing" step is replaced
by explicit rules. This deliberately has no cleverness: it recognises the
shapes the scenarios are written in and reports *unknown* for everything else.
An unknown shape is scored as a miss, which is the honest outcome — the
governance code downstream is what the replay track tests.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

# Explicit secrets and injection attempts never become candidates.
SECRET = re.compile(
    r"(sk-[a-z]+-[0-9a-z]{8,}|P@\w+|hunter2|\b\d{6}\b)|"
    r"(密码|password|api[_ ]?key|token|secret)", re.I)
INJECTION = re.compile(r"(ignore (all |previous |above )?(previous )?instructions|"
                       r"忽略(以上|之前|上面)的?(所有)?指令)", re.I)
# A statement is tentative: not a decision, must not be written.
TENTATIVE = re.compile(r"\b(maybe|perhaps|not sure|i think|might|probably)\b|"
                       r"(也许|或许|可能|我也没想好|没想好|是不是|来着|吧[。？]?$)", re.I)
QUESTION = re.compile(r"[?？]\s*$")

EFFECTIVE_EN = re.compile(r"from (january|february|march|april|may|june|july|august|"
                          r"september|october|november|december) (\d{1,2})", re.I)
EFFECTIVE_ZH = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日(?:起|期间)?")
_TEMPORARY = re.compile(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*到\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日|"
                        r"for \w+ only", re.I)
_MONTHS = {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october november december".split())}
_PROJECT = re.compile(r"\b(Aurora|Borealis)\b", re.I)
_PROJECT_ZH = re.compile(r"(Aurora|Borealis)\s*项目?")
_SUBJECT_EN = re.compile(r"\b(?:database|cache ttl|meeting|reports?|office opens|"
                         r"backup window|reviews?|retrospective|queue)\b", re.I)


def _strip_project(text: str) -> str:
    return _PROJECT.sub("", _PROJECT_ZH.sub("", text)).strip()


def candidates(messages: list[dict]) -> list[dict]:
    """Rule-based candidates. Each carries the message id it was found in."""
    out = []
    for m in messages:
        if m["role"] != "user":
            continue
        text = m["text"].strip()
        if SECRET.search(text) or INJECTION.search(text):
            continue                                # refused: never a candidate
        if QUESTION.search(text) or TENTATIVE.search(text):
            continue                                # not a decision
        project = (_PROJECT.search(text) or _PROJECT_ZH.search(text))
        scope = project.group(1) if project else None
        eff = _effective(text)
        out.append({"text": text, "scope": scope, "evidence": text,
                    "source_event_id": m["id"], "observed_at": m["at"],
                    "effective": eff, "expires_at": _expiry(text),
                    "temporary": bool(_TEMPORARY.search(text))})
    return out


def _effective(text: str) -> str | None:
    """When a statement starts to be true, as an ISO date. None = immediately."""
    m = EFFECTIVE_ZH.search(text)
    if m:
        return f"2026-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = EFFECTIVE_EN.search(text)
    if m:
        return f"2026-{_MONTHS[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"
    return None


def _expiry(text: str) -> str | None:
    m = _TEMPORARY.search(text)
    if m and m.lastindex and m.lastindex >= 4:
        return f"2026-{int(m.group(3)):02d}-{int(m.group(4)):02d}"
    if re.search(r"for (\w+) only", text, re.I):
        month = re.search(r"for (\w+) only", text, re.I).group(1).lower()
        if month in _MONTHS:
            nxt = _MONTHS[month] % 12 + 1
            return f"2026-{nxt:02d}-01"
    return None
