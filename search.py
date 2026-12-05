"""Rank timestamped windows from a local video index."""
import re


_QUOTED_SPEECH = re.compile(r'"[^"]*"')
_TRAILING_EXCLUSION = re.compile(
    r'(?:,\s*not(?!\s+only\b)\s+|\bwithout\s+)'
    r'([^,;.!?"]+?)[.!?]*\s*$',
    re.IGNORECASE,
)
_ARTICLES = {"a", "an", "the"}


def words(text):
    return set(re.findall(r"\w+", text.lower()))


def search(query, windows):
    terms = words(query)
    excluded = set()
    # Keep offsets aligned with the original query and block matches across speech.
    masked_query = _QUOTED_SPEECH.sub(
        lambda match: '"' * len(match.group()), query
    )
    exclusion = _TRAILING_EXCLUSION.search(masked_query)
    if exclusion:
        positive = words(query[:exclusion.start()])
        object_terms = words(exclusion.group(1)) - _ARTICLES
        if positive and object_terms:
            terms = positive
            excluded = object_terms

    ranked = []
    for window in windows:
        if excluded and excluded <= words(window["visual"]):
            continue
        matches = terms & words(window["visual"] + " " + window["speech"])
        if matches:
            ranked.append((len(matches), window))
    ranked.sort(key=lambda match: match[0], reverse=True)
    return [window for _, window in ranked]
