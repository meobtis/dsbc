"""How closely Aksharamukha follows the IAST of DSBC's own romanised books:  uv run python scripts/compare_translit.py

A pair is a Devanāgarī book and a romanised book (keyed in separately) with the same title once the Devanāgarī title is
transliterated; where several romanised books have it, the closest is taken. Both bodies are compared word by word
after headings and punctuation are dropped and spellings of nasals are folded (a nasal before a consonant, a final m and
ṁ count as ṃ). The agreement of a pair is twice the matching words over the words of both. Machine transliterations are
not counted. The result is the median over the pairs.
"""

from __future__ import annotations

import collections
import difflib
import re
import statistics
import unicodedata
from pathlib import Path

import yaml

from dsbc.translit import devanagari_to_iast

TEXTS = Path(__file__).resolve().parent.parent / "texts"


def books(script: str) -> dict:
    found = {}
    for path in sorted((TEXTS / script).rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            continue
        end = text.index("\n---\n", 3)
        meta = yaml.safe_load(text[4:end])
        if "book_id" in meta and "transliterated_from" not in meta:
            found.setdefault(str(meta["book_id"]), (meta["title"], text[end + 5 :]))  # a book, not its chapter files
    return found


def fold(text: str) -> str:
    text = unicodedata.normalize("NFC", text.lower()).replace("ṁ", "ṃ").replace("m̐", "ṃ")
    text = re.sub(r"[ṅñṇnm](?=[ \t]*[kgcjṭḍtdpb])", "ṃ", text)
    return re.sub(r"m(?![^\W\d_])", "ṃ", text)


def words(body: str) -> list:
    body = re.sub(r"(?m)^#.*$", "", body).replace("\\", "")
    return re.findall(r"[^\W\d_]+(?:[̀-ͯ]+[^\W\d_]*)*", fold(body))


def title_key(title: str) -> str:
    return re.sub(r"[^a-zāīūṛṝḷṅñṭḍṇśṣṃḥ]", "", fold(title))


def main() -> None:
    romanised, devanagari = books("romanized"), books("devanagari")
    by_title = collections.defaultdict(list)
    for ident, (title, body) in romanised.items():
        by_title[title_key(title)].append(words(body))
    scores = []
    for title, body in devanagari.values():
        candidates = by_title.get(title_key(devanagari_to_iast(title)))
        if not candidates:
            continue
        theirs = words(devanagari_to_iast(body))
        best = 0.0
        for mine in candidates:
            if mine and theirs:
                blocks = difflib.SequenceMatcher(None, mine, theirs, autojunk=False).get_matching_blocks()
                best = max(best, 2 * sum(b.size for b in blocks) / (len(mine) + len(theirs)))
        if best or theirs:
            scores.append(best)
    print(f"{len(scores)} pairs; median agreement {statistics.median(scores):.4f}; "
          f"{sum(s >= 0.99 for s in scores)} agree in 99% of words or more, {sum(s < 0.95 for s in scores)} in less than 95%")


if __name__ == "__main__":
    main()
