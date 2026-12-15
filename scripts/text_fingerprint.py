#!/usr/bin/env python3
"""Privacy-preserving text fingerprints for automatic AI attribution.

Text is reduced to overlapping 8-word windows ("shingles"); each window is
stored only as the first 16 hex characters of its SHA-256. This lets the
report measure how much of the *current* manuscript still matches text that
was recorded entering it from an AI tool, without storing the text and
without writing markers into the LaTeX source.

Tokenization must stay identical to vscode-provenance/classify.js
(`words` / `shingles`); tests/test_text_fingerprint.py checks parity.
"""
import hashlib
import re
import unicodedata

K = 8           # words per shingle
MIN_WORDS = 4   # shorter inserts are not fingerprinted
KEY_ARG_RE = re.compile(r"\\(?:documentclass|usepackage|RequirePackage|begin|end|label|ref|eqref|autoref|cref|Cref|cite[a-zA-Z]*|nocite|input|include|includegraphics|bibliography|bibliographystyle|addbibresource|url|href)\*?(?:\[[^\]]*\])*(?:\{[^}]*\})?")
COMMAND_RE = re.compile(r"\\[A-Za-z@]+\*?")
SPLIT_RE = re.compile(r"[\W_]+")


def _strip_comment(line):
    prev = ""
    for i, ch in enumerate(line):
        if ch == "%" and prev != "\\":
            return line[:i]
        prev = ch
    return line


def words(text):
    out = []
    for line in text.splitlines():
        line = COMMAND_RE.sub(" ", KEY_ARG_RE.sub(" ", _strip_comment(line)))
        line = unicodedata.normalize("NFKC", line).lower()
        out.extend(t for t in SPLIT_RE.split(line) if t)
    return out


def _h(ws):
    return hashlib.sha256(" ".join(ws).encode("utf-8")).hexdigest()[:16]


def shingles(text):
    """Unique, sorted shingle hashes for a piece of inserted text."""
    ws = words(text)
    if len(ws) < MIN_WORDS:
        return []
    if len(ws) < K:
        return [_h(ws)]
    return sorted({_h(ws[i:i + K]) for i in range(len(ws) - K + 1)})


def covered_words(text, shingle_set):
    """(words covered by any shingle in shingle_set, total words) for a document."""
    ws = words(text)
    n = len(ws)
    if not n or not shingle_set:
        return 0, n
    if n < K:
        return (n, n) if n >= MIN_WORDS and _h(ws) in shingle_set else (0, n)
    covered = bytearray(n)
    for i in range(n - K + 1):
        if _h(ws[i:i + K]) in shingle_set:
            covered[i:i + K] = b"\x01" * K
    return sum(covered), n
