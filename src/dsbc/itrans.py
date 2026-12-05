"""Passages that DSBC's page holds in ITRANS (ASCII) romanisation, written in the script of the book.

Only the passages that data/repairs.json lists are converted. The scheme is the one those passages use: aa/A, ii/I and
uu/U for the long vowels, RRi (RR before a consonant) for vocalic r, T D N S for the retroflexes, sh for ś, ch for c,
chh for ch, M and H for anusvāra and visarga, .a for the avagraha, ~n and ~N for the palatal and velar nasals, and
a full stop standing alone for a danda.
"""

import re

from aksharamukha import transliterate

TOKENS = {
    "~N": "ṅ", "~n": "ñ", "RRi": "ṛ", "RRI": "ṝ", "RR": "ṛ", "chh": "ch", "ch": "c", "sh": "ś",
    "aa": "ā", "ii": "ī", "uu": "ū", ".a": "'", "A": "ā", "I": "ī", "U": "ū", "Th": "ṭh", "T": "ṭ", "Dh": "ḍh",
    "D": "ḍ", "N": "ṇ", "S": "ṣ", "M": "ṃ", "H": "ḥ",
}
TOKEN = re.compile("|".join(re.escape(t) for t in sorted(TOKENS, key=len, reverse=True)))
DANDA = re.compile(r"(?<= )\.\.?(?= |$)")
LABEL = re.compile(r"(\(\d+\.\d+\.\d+\.ad[\d-]*\))")  # a section label, kept as it is
LATIN_RUN = re.compile(r"[A-Za-zÀ-ɏ̀-ͯḀ-ỿ']+")


def _outside_labels(text: str, convert) -> str:
    return "".join(part if i % 2 else convert(part) for i, part in enumerate(LABEL.split(text)))


def _iast(text: str) -> str:
    text = DANDA.sub(lambda m: "|" * len(m.group(0)), text)
    return TOKEN.sub(lambda m: TOKENS[m.group(0)], text)


def _devanagari(text: str) -> str:
    def run(m: re.Match) -> str:
        return transliterate.process("IAST", "Devanagari", m.group(0))

    text = re.sub("आ(?=[a-z])", "aa", text)  # a word of which only the first letter was converted
    return LATIN_RUN.sub(run, _iast(text)).replace("||", "॥").replace("|", "।")


def to_iast(text: str) -> str:
    return _outside_labels(text, _iast)


def to_devanagari(text: str) -> str:
    return _outside_labels(text, _devanagari)
