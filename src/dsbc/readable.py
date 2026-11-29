"""Rules for readable Markdown, shared by the MEOBTIS source repositories.

This file is kept identical in every repository that generates Sanskrit text in Markdown.

The layout: a "# Title", headings for chapters and sections, one paragraph per line with a
blank line between paragraphs, one verse line per line (two trailing spaces for the break)
with a blank line between stanzas. Line, page and folio numbers are left out; section and
verse numbers are kept. The files are ordinary Markdown, so anything in the text that
Markdown would read as markup is escaped.
"""

from __future__ import annotations

import re
import unicodedata

# Long prose with no paragraphing in the source is broken after a sentence once it is this long.
PARAGRAPH_TARGET = 600
PARAGRAPH_LIMIT = 1000

DANDA = r"(?:\|\||//|\|(?!\|)|॥|।)"
DOUBLE_DANDA = r"(?:\|\||//|॥)"
# A verse number as printed between or after dandas: 12, 1.12, 3,4, १२, 12ab, (12), [12].
VERSE_NUMBER = r"[(\[]?[\d०-९]+(?:[.,:\-][\d०-९]+)*[a-fA-F]?[)\]]?"
STANZA_END = re.compile(rf"{DOUBLE_DANDA}(?:\s*{VERSE_NUMBER}\s*(?:{DOUBLE_DANDA}|\|)?[)\]]?)?\s*$")


def clean_spaces(text: str) -> str:
    """NFC, ordinary spaces, no runs of spaces."""
    text = unicodedata.normalize("NFC", text).replace(" ", " ").replace("\t", " ")
    return re.sub(r" {2,}", " ", text).strip()


def escape(text: str) -> str:
    """Make one line (or paragraph) of source text safe to put in Markdown as it stands.

    Apply it to text from the source only, never to Markdown the converter writes itself
    (headings' "#", footnote marks, emphasis the converter intends).
    """
    text = text.replace("\\", "\\\\")
    text = re.sub(r"([*`~])", r"\\\1", text)
    # "_" starts emphasis only at the edge of a word.
    text = re.sub(r"(?<![^\W_])_|_(?![^\W_])", r"\\_", text)
    text = re.sub(r"<(?=[A-Za-z/!?])", r"\\<", text)  # not an HTML tag
    text = re.sub(r"&(?=#?\w+;)", r"\\&", text)  # not a character reference
    text = text.replace("](", "]\\(")  # not a link
    text = re.sub(r"\[(?=\^)", r"\\[", text)  # not a footnote
    text = re.sub(r"^\[(?=[^\]]*\]:)", r"\\[", text)  # not a link definition
    return escape_start(text)


def escape_start(line: str) -> str:
    """Keep the start of a line from opening a heading, list, quotation, rule or table."""
    line = line.lstrip()  # four spaces would make a code block
    if re.fullmatch(r"[-=_|:\s]*[-=|][-=_|:\s]*", line) or re.fullmatch(r"(?:[-_]\s*){3,}", line):
        return "\\" + line  # a rule, a setext underline or a table row
    if re.match(r"(#{1,6}|[-+])(\s|$)", line) or line.startswith(">"):
        return "\\" + line
    # Only ASCII digits open a list: "१." needs no escape.
    return re.sub(r"^([0-9]{1,9})([.)])(?=\s|$)", r"\1\\\2", line)


def ends_stanza(line: str) -> bool:
    """Whether a verse line closes its stanza (double danda, with or without a number)."""
    return bool(STANZA_END.search(line))


def verse(lines: list[str]) -> str:
    """A stanza from lines that are already escaped."""
    return "  \n".join(line.strip() for line in lines if line.strip())


def stanzas(lines: list[str]) -> list[str]:
    """Verse lines (already escaped) grouped into stanzas at each closing double danda."""
    result, current = [], []
    for line in lines:
        if not line.strip():
            if current:
                result.append(verse(current))
                current = []
            continue
        current.append(line)
        if ends_stanza(line):
            result.append(verse(current))
            current = []
    if current:
        result.append(verse(current))
    return result


def join_wrapped(lines: list[str]) -> str:
    """Lines of running prose as one line. A word divided by a hyphen at a line end is joined."""
    text = ""
    for line in (l.strip() for l in lines):
        if not line:
            continue
        if not text:
            text = line
        elif re.search(r"[^\W\d_]-$|[ऀ-ॣॱ-ॿ]-$", text) and re.match(r"[^\W\d_]|[ऀ-ॣ]", line):
            text = text[:-1] + line
        else:
            text += " " + line
    return re.sub(r" {2,}", " ", text)


def paragraphs(text: str, target: int = PARAGRAPH_TARGET, limit: int = PARAGRAPH_LIMIT) -> list[str]:
    """Break very long unparagraphed prose (not yet escaped) after a sentence."""
    if len(text) <= limit:
        return [text] if text else []
    # A sentence ends at a danda, together with any number that follows it.
    pieces = re.split(
        r"(?<=[|।॥/])(?<!//\s)(?!\s*[|।॥/)\]])(?!\s*[(\[]?[\d०-९][\d०-९.,]*[)\]]?\s*[|।॥/])\s+", text
    )
    result, current = [], ""
    for piece in pieces:
        current = f"{current} {piece}" if current else piece
        if len(current) >= target:
            result.append(current)
            current = ""
    if current:
        if result and len(current) < target // 3:
            result[-1] += " " + current
        else:
            result.append(current)
    return result


def front_matter(fields: dict) -> str:
    """YAML front matter, keys in the order given. Uses PyYAML if it is installed."""
    try:
        import yaml
    except ImportError:
        import json

        # A JSON value is also a YAML value.
        body = "".join(f"{key}: {json.dumps(value, ensure_ascii=False)}\n" for key, value in fields.items())
    else:
        body = yaml.safe_dump(fields, allow_unicode=True, sort_keys=False, default_flow_style=False, width=10**6)
    return f"---\n{body}---\n"


def document(fields: dict, title: str, blocks: list[str]) -> str:
    """A whole file: front matter, title and blocks separated by blank lines."""
    text = "\n\n".join(block.rstrip("\n") for block in blocks if block.strip())
    return f"{front_matter(fields)}\n# {escape(title)}\n\n{text}\n"
