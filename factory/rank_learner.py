"""Fit a small pairwise ranker and compile it to dependency-free product code."""
import math
from pathlib import Path

# Each pair describes a desirable and undesirable moment for the same query.
# Channels are lexical overlap, sentence similarity and frame similarity.
PREFERENCES = [
    ((.0,.68,.08),(.0,.18,.09)),  # reworded dialogue
    ((.0,.08,.37),(.0,.2,.06)),   # silent visual match
    ((.95,.57,.27),(.20,.15,.12)), # exact spoken phrase
    ((.65,.62,.36),(.65,.58,.08)), # similar takes, different visible object
    ((.32,.71,.29),(.49,.18,.11)), # meaning outranks incidental words
    ((.74,.44,.23),(.20,.55,.22)), # precise object name
]


def build(candidate):
    weights = [0.,0.,0.]
    for _ in range(500):
        gradient = [0.,0.,0.]
        for preferred, other in PREFERENCES:
            delta = [a-b for a,b in zip(preferred,other)]
            margin = sum(w*x for w,x in zip(weights,delta))
            scale = 1 / (1 + math.exp(margin))
            for i in range(3):
                gradient[i] += scale * delta[i]
        weights = [max(0.,w+.15*(g/len(PREFERENCES)-.02*w)) for w,g in zip(weights,gradient)]
    total = sum(weights)
    fitted = tuple(round(w/total,6) for w in weights)
    source = f'''"""Score moment candidates using weights fitted to pairwise relevance preferences."""
WEIGHTS = {fitted!r}


def rank_signals(signals):
    """Return original positions in descending relevance, preserving ties."""
    def score(index):
        return sum(weight * value for weight, value in zip(WEIGHTS, signals[index]))

    return sorted(range(len(signals)), key=score, reverse=True)
'''
    (candidate / "retrieval.py").write_text(source)
    return f"Fitted {len(PREFERENCES)} preference pairs. Exported weights {fitted}."
