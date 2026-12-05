"""Rank timestamped windows from a local video index."""
import re


def words(text):
    return set(re.findall(r"\w+", text.lower()))


def search(query, windows):
    terms = words(query)
    ranked = []
    for window in windows:
        matches = terms & words(window["visual"] + " " + window["speech"])
        if matches:
            ranked.append((len(matches), window))
    ranked.sort(key=lambda match: match[0], reverse=True)
    return [window for _, window in ranked]
