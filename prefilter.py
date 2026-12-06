"""
A cheap gate before the LLM.

Most articles GDELT links to are not about political violence in Pakistan
(Navy Day greetings, cricket, foreign news that mentions Karachi). Asking an
LLM about each of them wastes the free daily quota. This gate only removes
articles that contain none of the usual violence words, in English or Urdu.

It is deliberately generous: an article passes if any one word appears. On 60
hand-read headlines from this project the same idea kept every real conflict
item (the LLM still decides relevance for everything that passes).
"""

import re

ENGLISH = (
    r"kill(?:ed|ing|ings|s)?|shot|shoot(?:ing|ings|out)?|firing|gunmen|gunman|"
    r"gunfire|attack(?:ed|s|ers)?|blast|explosion|explosive|bomb(?:ing|er|s)?|"
    r"suicide|militants?|terroris[mt]s?|insurgen(?:t|ts|cy)|separatists?|"
    r"martyr(?:ed|s|dom)?|shaheed|casualt(?:y|ies)|wounded|injured|dead|"
    r"death toll|slain|murder(?:ed)?|ambush(?:ed)?|hostages?|kidnap(?:ped|ping)?|"
    r"abduct(?:ed|ion)?|encounter|clash(?:es|ed)?|skirmish(?:es)?|"
    r"security forces|law enforcement|counter[- ]terrorism|ctd|"
    r"curfew|riot(?:s|ers)?|protest(?:s|ers)?|mob|lynch(?:ed|ing)?|"
    r"drone strike|airstrike|air strike|shelling|landmine|ied|"
    r"ttp|blA|bla|isp[rk]|khawarij|fitna|extremis[mt]s?|sectarian|"
    r"target killing|extortion|arrested"
)

URDU = (
    "حملہ|دھماکہ|دھماکا|فائرنگ|ہلاک|جاں بحق|شہید|دہشت گرد|دہشتگرد|"
    "مسلح|اغوا|یرغمال|زخمی|مقابلہ|جھڑپ|خودکش|بم|قتل|ٹارگٹ کلنگ|"
    "کرفیو|احتجاج|مظاہرہ|فتنہ"
)

_PATTERN = re.compile(
    rf"\b(?:{ENGLISH})\b|(?:{URDU})", re.IGNORECASE
)


def has_conflict_terms(article):
    """True when the article mentions at least one violence term."""
    return bool(_PATTERN.search(article or ""))


def matched_terms(article, limit=5):
    seen = []
    for match in _PATTERN.finditer(article or ""):
        word = match.group(0).casefold()
        if word not in seen:
            seen.append(word)
        if len(seen) >= limit:
            break
    return seen
