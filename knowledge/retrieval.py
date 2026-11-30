"""Deterministic lexical retrieval for a small curated corpus."""
import difflib
import math
import re
from collections import Counter
from dataclasses import dataclass
from .models import Chunk

STOP_WORDS = set('a an the is are was were be do does can could would should i me my you your we our to of for in on at and or with about what which how why when where please tell find some any information'.split())
SYNONYMS = {'friends': 'social', 'friend': 'social', 'friendship': 'social', 'lonely': 'loneliness', 'activities': 'activity', 'programs': 'program', 'groups': 'group', 'books': 'book', 'costs': 'cost'}
SYNONYMS.update({'connection': 'social', 'connections': 'social', 'connected': 'social',
                 'socially': 'social', 'isolation': 'loneliness', 'isolated': 'loneliness'})

def stem(word):
    """Light suffix stripping so "joining", "joined" and "joins" all match "join"."""
    if len(word) <= 4 or word.isdigit():
        return word
    if word.endswith('ies'):
        return word[:-3] + 'y'
    if word.endswith('es') and word[:-2].endswith(('s', 'x', 'z', 'ch', 'sh')):
        return word[:-2]
    if word.endswith('s') and not word.endswith(('ss', 'us', 'is')):
        word = word[:-1]  # Then "meetings" continues on to "meet".
    for suffix in ('ing', 'ed'):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3 and not word.endswith('eed'):
            base = word[:-len(suffix)]
            # "running" -> "run", but keep "call" -> "call".
            if len(base) > 3 and base[-1] == base[-2] and base[-1] not in 'lsz':
                base = base[:-1]
            return base
    return word

def normalize(word):
    word = stem(SYNONYMS.get(word, word))
    return SYNONYMS.get(word, word)

def terms(text):
    return [normalize(w) for w in re.findall(r'[a-z0-9]+', text.lower()) if w not in STOP_WORDS]

def correct_typos(query, vocabulary):
    """Swap a misspelled query word for the closest word our sources use."""
    corrected = set()
    for word in query:
        if word in vocabulary or len(word) < 4 or word.isdigit():
            corrected.add(word)
            continue
        close = difflib.get_close_matches(word, vocabulary, n=1, cutoff=0.8)
        corrected.add(close[0] if close else word)
    return corrected

@dataclass(frozen=True)
class Passage:
    chunk: Chunk
    score: float

def retrieve(question, top_k=4):
    query = set(terms(question))
    if not query or top_k <= 0:
        return []
    chunks = list(Chunk.objects.select_related('document__source').all())
    corpus = [terms(c.document.title + ' ' + c.text + ' ' + ' '.join(str(v) for v in c.document.metadata.values())) for c in chunks]
    frequencies = Counter(w for words in corpus for w in set(words))
    query = correct_typos(query, frequencies.keys())
    ranked = []
    for chunk, words in zip(chunks, corpus):
        metadata = chunk.document.metadata
        # Respect explicit program constraints; don't recommend a paid or
        # in-person record just because another query word matched.
        constraints = {
            'format': [('online', 'online'), ('in person', 'in person')],
            'time_of_day': [(v, v) for v in ('morning', 'afternoon', 'evening')],
            'cost': [('free', 'free')],
        }
        incompatible = any(
            re.search(r'\b' + re.escape(phrase) + r'\b', question.lower())
            and key in metadata and str(metadata[key]).lower() != expected
            for key, choices in constraints.items() for phrase, expected in choices
        )
        if incompatible:
            continue
        counts = Counter(words)
        matched = query & counts.keys()
        if not matched or len(matched) / len(query) < 0.3:
            continue
        score = sum(math.log(1 + len(chunks) / frequencies[w]) * counts[w] / (counts[w] + 1) for w in matched)
        score *= len(matched) / len(query)
        ranked.append(Passage(chunk, score))
    return sorted(ranked, key=lambda p: (-p.score, p.chunk.pk))[:top_k]
