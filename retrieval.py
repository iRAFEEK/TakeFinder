# retrieval.py

def rank_signals(signals):
    """
    Combine independent moment retrieval signals.
    Replaced by a verified factory build.
    """
    if not signals:
        return []
    
    # Calculate combined relevance using a simple weighted sum
    weighted_relevance = [(i, lexical + sentence + visual) for i, (lexical, sentence, visual) in enumerate(signals)]
    
    # Sort by descending combined relevance, stable order for ties
    sorted_indices = [i for i, _ in sorted(weighted_relevance, key=lambda x: x[1], reverse=True)]
    
    return sorted_indices
