"""Step 1: compares reports with the rules on my card (FA23-BCS-046)."""
import heapq
import re

LIMIT = 350
TOP = 5


def fingerprints(text):
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 4]
    return set(zip(words, words[1:], words[2:]))


def score(a, b):
    larger = max(len(a), len(b))
    return 1000 * len(a & b) // larger if larger else 0


def best(pairs):
    """The pairs with the highest scores; equal scores are ordered by report number."""
    return heapq.nsmallest(TOP, pairs, key=lambda p: (-p[2], p[0], p[1]))


def compare(prints, first, last):
    """Compares each report first ... last-1 with all later ones."""
    compared, flagged, top = 0, 0, []
    for i in range(first, last):
        row = [(i, j, score(prints[i], prints[j])) for j in range(i + 1, len(prints))]
        compared += len(row)
        flagged += sum(s >= LIMIT for _, _, s in row)
        top = best(top + row)
    return {"compared": compared, "flagged": flagged, "top": top}


def merge(answers):
    return {
        "compared": sum(a["compared"] for a in answers),
        "flagged": sum(a["flagged"] for a in answers),
        "top": best([pair for a in answers for pair in a["top"]]),
    }
