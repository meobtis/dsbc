"""Turn the lines of a DSBC page into Markdown paragraphs and verse.

The source's own breaks come first: lines separated by the page's ordinary line break form a group, and any larger
break separates groups. Within a group the lines are either verse (kept, one to a line) or prose that was wrapped at a
fixed width (joined). Double dandas followed by more text start a new stanza only where the metre shows that it is
verse. The rules for Markdown itself are in :mod:`dsbc.readable`.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from . import readable
from .numbers import Line

# ---------------------------------------------------------------------------------------------------------------------
# The source's breaks


def strength(gap: str) -> int:
    """How strong a source break is: line breaks count most, then the start or end of blocks."""
    blocks = len(re.findall(r"[pd]", gap))
    return 10 * gap.count("b") + (12 + (blocks - 1) if blocks else (12 if re.search(r"[PD]", gap) else 0))


def weaker(a: str, b: str) -> str:
    return a if strength(a) <= strength(b) else b


def line_break_strength(lines: List[Line]) -> int:
    """The strength of this page's ordinary line break; anything stronger separates paragraphs or stanzas."""
    counts = Counter(strength(line.gap) for line in lines[1:])
    total = sum(counts.values())
    if not total:
        return 0
    base = next(
        (s for s in sorted(counts) if counts[s] >= 2 and counts[s] / total >= 0.05), counts.most_common(1)[0][0]
    )
    # In pages written as one paragraph element per line, a few <br> inside paragraphs must not turn every
    # paragraph element into a paragraph break.
    blocks = sum(n for s, n in counts.items() if 12 <= s <= 13)
    if base < 12 and counts[base] / total < 0.25 and blocks / total > 0.7:
        base = 13
    return base


# ---------------------------------------------------------------------------------------------------------------------
# What a line looks like

LETTER = r"[^\W\d_]|[ऀ-ॣॱ-ॿ]"
DOUBLE = r"(?:\|\||//|॥|।।)"  # the last is two single dandas typed for a double one
HYPHEN_END = re.compile(r"(?:[^\W\d_]|[ऀ-ॣॱ-ॿ]|[̀-ͯ‌‍])-$")
BRACKET_HYPHEN_END = re.compile(r"[)\]>]-$")
CLOSERS = r"[)\]\"”’'>\s]*"
END_PUNCT = re.compile(
    rf"(?:\|\||//|[|।॥.,;:?!/])(?:\s*[\[(<]?[\d०-९][\d०-९.,\-– ]*[\])>]?\s*(?:\|\||//|[|।॥])?)?{CLOSERS}$"
    r"|(?:\s[-–—]+|--|—)$"
)
STANZA_END = re.compile(
    rf"{DOUBLE}(?:\s*[\[(<]?[\d०-९][\d०-९.,\-– ]*[\])>]?\s*(?:{DOUBLE}|[|।])?)?{CLOSERS}$"
)
# Sentence punctuation with more text after it on the same line.
MID_PUNCT = re.compile(r"(?:\||।|॥|//|[.?!])(?![\s\d०-९|।॥/)\]\"”’'.\-–])\s*\S|(?:\||।|॥|//|[.?!])\s+(?![\d०-९|।॥/)\]\"”’'.\-–])\S")
ENUMERATOR = re.compile(r"^(?:\(?[\d०-९]+(?:\.[\da-z०-९]+)*[.)]\)?|\([\d०-९a-z]{1,4}(?:\.[\da-z०-९]+)*\)|\[[\d०-९.]+\]|[\d०-९]+[.।])(?=\s|$)")

PROSE_LENGTH = 110
VERSE_LENGTH = 200
WINDOW = 200  # lines: how much of a page is looked at where its wrapping changes from part to part

DEVA_CONSONANT = re.compile(r"[\u0915-\u0939\u0958-\u095f]")
DEVA_ASPIRATE = re.compile(r"[खघछझठढथधफभ]")
DEVA_REPLACES_A = re.compile(r"[\u093e-\u094d\u0962\u0963]")  # vowel signs and virama
DEVA_DIPHTHONG = re.compile(r"[ऐऔैौ]")


def length(text: str) -> int:
    """The length of a line as IAST would write it, so that both scripts of a book are measured alike."""
    if not re.search(r"[\u0900-\u097f]", text):
        return len(text)
    return (
        len(text)
        + len(DEVA_CONSONANT.findall(text))  # the inherent "a"
        + len(DEVA_ASPIRATE.findall(text))  # "kh"
        + len(DEVA_DIPHTHONG.findall(text))
        - len(DEVA_REPLACES_A.findall(text))
        - text.count("\u093c")
    )


def _plain(text: str) -> str:
    """A line without the things that look like punctuation but do not end a sentence."""
    text = re.sub(r"\.{2,}|…", " ", text)  # lacunae
    return re.sub(r"^[(\[]?[\d०-९]+(?:\.[\d०-९]+)*[.)\]।]\s*", "", text)  # a number at the start


def ends_punct(text: str) -> bool:
    return bool(END_PUNCT.search(text))


def closes_stanza(text: str) -> bool:
    return bool(STANZA_END.search(text))


def mid_punct(text: str) -> int:
    return len(MID_PUNCT.findall(_plain(text)))


def hyphen_end(text: str) -> bool:
    return bool(HYPHEN_END.search(text) or BRACKET_HYPHEN_END.search(text))


def starts_letter(text: str) -> bool:
    return bool(re.match(LETTER, text))


# A hyphen at a line end is also the dash that introduces a quotation ("tathā coktam-"). It does so after the words
# for "said" and the like, and before a new word: one beginning with a vowel, which no divided word's second half does
# unless the first half stops on a consonant that cannot end a word.
QUOTING = re.compile(
    r"(?:āha|āhuḥ|āhuś|ūcuḥ|uktam|uktaṃ|uktaṁ|ktam|ktaṃ|ktaṁ|hitam|hitaṃ|hitaṁ|ṣitam|ṣitaṃ|rṇitam|"
    r"ucyate|vocat|śrūyate|śrūyatām|śāstram|gāthāyām|pāṭhaḥ|\btathāhi|(?<![^\W\d_])hi|"
    r"आह|आहुः|आहुश्|ऊचुः|उक्तम्|उक्तं|क्तम्|क्तं|हितम्|हितं|षितम्|षितं|र्णितम्|उच्यते|वोचत्|श्रूयते|श्रूयताम्|"
    r"शास्त्रम्|गाथायाम्|पाठः|तथाहि|(?<![ऀ-ॣ])हि|"
    r"ाह|ाहुः|ाहुश्|ूचुः)-$"  # the same words after sandhi: "ityāha", "evamāhuḥ"
)
AHA = re.compile(r"(?:āha|आह|ाह)-$")
AHA_WORD = re.compile(r"r|ny|ṇ|र|न्य|ण")  # "vyāha-rati", "āha-nyate": the word goes on
NEW_VOWEL = re.compile(r"[aāiīuūṛṝḷḹeoAĀIĪUŪṚEO\u0904-\u0914\u0950\u0960\u0961]")
HALF_WORD = re.compile(r"(?:[yvhśṣsḷlṇ]|bh|dh|th|ph|kh|gh|ch|jh|ḍh|ṭh)-$")


# What no word can begin with, so that the line before it holds the first half: "r" before a consonant, a doubled
# consonant, or a vowel sign.
IMPOSSIBLE_START = re.compile(
    r"r[kgcjṭḍtdpbmnṇyvśṣsh]|([kgcjṭḍtdnpbmylvśs])\1|[\u093e-\u094d]|र्|([\u0915-\u0939])्\2"
)
HALF_WORD_DEVA = re.compile(r"[यवहशषसळलणभधथफखघछझढठ]्-$")


@dataclass(frozen=True)
class Rules:
    """What is particular to one book (data/hyphens.json and data/layout.json)."""

    dash_book: bool = False  # a hyphen at a line end introduces a quotation unless a word is plainly divided
    dashes: Sequence[Tuple[str, str]] = ()  # (end of one line, start of the next): a dash
    words: Sequence[Tuple[str, str]] = ()  # the same: a divided word
    wrapped: Optional[bool] = None  # True: every page is wrapped prose, whatever it looks like
    by_part: bool = False  # wrapping changes within a page, and is judged part by part
    numbered_prose: bool = True  # False for commentaries, whose numbers close paragraphs of prose
    marker_headings: bool = False  # a line "॥ १ ॥" heads the list that follows it
    headings: Sequence[str] = ()  # lines of a page, in order, that head parts of it which are not the book's work


NO_RULES = Rules()


def last_word(line: str) -> str:
    words = line[:-1].split()
    return words[-1] if words else ""


def _listed(pairs: Sequence[Tuple[str, str]], line: str, following: str) -> bool:
    """Whether a pair of lines is one listed: the last word (or, after "*", its end) and the start of the next line."""
    if not pairs:
        return False
    word = last_word(line).lstrip("([{<“\"'‘")
    return any(
        following.startswith(right) and (word.endswith(left[1:]) if left.startswith("*") else word == left)
        for left, right in pairs
    )


def compound(line: str) -> bool:
    """Whether the line ends inside a compound that the source writes with hyphens ("dharma-bala-jñāna-")."""
    word = last_word(line)
    return word.count("-") >= 2 and word[-1] not in ")]>" and not re.search(r"(?:[mtṃṁḥ]|्|ं|ः)$", word)


def divided(line: str, following: str, rules: Rules = NO_RULES) -> bool:
    """Whether a word is divided between a line and the following one, with a hyphen."""
    if not (hyphen_end(line) and starts_letter(following)):
        return False
    if _listed(rules.dashes, line, following):
        return False
    if _listed(rules.words, line, following):
        return True
    if rules.dash_book:
        return bool(
            IMPOSSIBLE_START.match(following)
            or HALF_WORD.search(line)
            or HALF_WORD_DEVA.search(line)
            or compound(line)
        )
    if QUOTING.search(line) and not (AHA.search(line) and AHA_WORD.match(following)):
        return False
    return not (NEW_VOWEL.match(following) and not HALF_WORD.search(line))


def long_line(text: str) -> bool:
    """A line that is a paragraph of prose by itself, not a line of verse."""
    size = length(text)
    if size > VERSE_LENGTH:
        return True
    mid = mid_punct(text)
    if size > PROSE_LENGTH:
        return not (ends_punct(text) and mid <= 1)
    return size > 80 and mid >= 2


def is_wrapped(lines: List[Line]) -> Optional[bool]:
    """Whether a page is prose wrapped at a fixed width. None if it is too short to tell."""
    texts = [line.text for line in lines]
    n = len(texts)
    if n < 8:
        return None
    # The width of a line in the characters of its own script, as the page was typed.
    if sum(len(t) > 130 for t in texts) / n > 0.04:
        return False
    hyphen = sum(hyphen_end(t) for t in texts) / n
    mid = sum(bool(mid_punct(t)) for t in texts) / n
    no_end = sum(not ends_punct(t) for t in texts) / n
    return (mid >= 0.15 and no_end >= 0.2) or (hyphen >= 0.12 and mid >= 0.1) or no_end >= 0.56


# ---------------------------------------------------------------------------------------------------------------------
# Groups, and the prose and verse inside them

Block = Tuple[str, List[str]]  # ("prose" or "verse", source lines)


def line_width(lines: List[Line]) -> int:
    """The length that all but the longest tenth of a page's lines stay within."""
    return sorted(length(line.text) for line in lines)[int(len(lines) * 0.9)]


def groups(lines: List[Line], flags: List[bool], rules: Rules) -> List[List[int]]:
    """The positions of the lines of each group; ``flags`` says for each line whether it is in wrapped prose."""
    base = line_break_strength(lines)
    result: List[List[int]] = []
    for i, line in enumerate(lines):
        if not result:
            result.append([i])
            continue
        previous = lines[result[-1][-1]].text
        # A word divided at a line end, or a sentence cut by a page number, goes on over a larger break.
        continues = (
            divided(previous, line.text, rules) and (flags[i] or line.after_number or long_line(previous))
        ) or (
            line.after_number
            and not ends_punct(previous)
            and not HEADING.fullmatch(previous)
            and starts_letter(line.text)
        )
        if strength(line.gap) <= base or continues:
            result[-1].append(i)
        else:
            result.append([i])
    return result


def _verse_run(texts: List[str], start: int) -> Optional[int]:
    """In wrapped prose: the last line of a stanza that begins at ``start``, if one does."""
    for end in range(start, min(start + 8, len(texts))):
        text = texts[end]
        if length(text) > PROSE_LENGTH or mid_punct(text):
            return None
        if closes_stanza(text):
            run = texts[start : end + 1]
            if len(run) < 2 or sum(map(ends_punct, run)) / len(run) < 0.4 or min(map(length, run[:-1])) < 8:
                return None
            return end
    return None


def _wrapped_blocks(texts: List[str], width: int, rules: Rules) -> List[Block]:
    whole = 2 <= len(texts) <= 8 and all(
        length(t) <= PROSE_LENGTH and not mid_punct(t) and ends_punct(t) for t in texts
    )
    if whole:
        return [("verse", texts)]
    blocks: List[Block] = []
    prose: List[str] = []
    i = 0
    while i < len(texts):
        end = _verse_run(texts, i)
        if end is not None and (
            i == 0
            or ends_punct(texts[i - 1])
            or (length(texts[i - 1]) < 0.6 * width and not divided(texts[i - 1], texts[i], rules))
        ):
            if prose:
                blocks.append(("prose", prose))
                prose = []
            blocks.append(("verse", texts[i : end + 1]))
            i = end + 1
            continue
        text = texts[i]
        if prose and ENUMERATOR.match(text) and (ends_punct(prose[-1]) or length(prose[-1]) < 0.6 * width):
            blocks.append(("prose", prose))
            prose = []
        prose.append(text)
        i += 1
    if prose:
        blocks.append(("prose", prose))
    return blocks


def _lined_blocks(lines: List[Line], flat: bool, rules: Rules) -> List[Block]:
    """A group in a page whose lines are the source's own: verse lines and one-line paragraphs."""
    blocks: List[Block] = []
    for position, line in enumerate(lines):
        text = line.text
        kind = "prose" if long_line(text) else "verse"
        following = lines[position + 1] if position + 1 < len(lines) else None
        # The first of two short lines that the source set one under the other: verse that prose leads into.
        opens_verse = (
            following is not None
            and following.gap == "b"
            and kind == "verse"
            and ends_punct(text)
            and not mid_punct(text)
            and not long_line(following.text)
        )
        if blocks:
            last_kind, last = blocks[-1]
            previous = last[-1]
            joined_word = divided(previous, text, rules) and (
                last_kind == "prose" or kind == "prose" or mid_punct(previous) or mid_punct(text)
            )
            unfinished = (
                last_kind == "prose"
                and long_line(previous)
                and not ends_punct(previous)
                and starts_letter(text)
                and not text[:1].isupper()
                and not opens_verse
            )
            if joined_word or unfinished:
                blocks[-1] = ("prose", last + [text])
                continue
            if kind == "verse" and last_kind == "verse" and not closes_stanza(previous):
                # Where the page gives no paragraphing, two unpunctuated lines are two headings, not a stanza,
                # unless only a page number parted them.
                if line.after_number or not (flat and not ends_punct(previous) and not ends_punct(text)):
                    last.append(text)
                    continue
        blocks.append((kind, [text]))
    return blocks


DANDAS_ONLY = re.compile(r"(?:(?:\|\||//|[|।॥])\s*)+")
NUMBER_ONLY = re.compile(r"<[\d०-९][\d०-९.\-–,]*>|\([\d०-९][\d०-९.\-–,]*\)|\[[\d०-९][\d०-९.\-–,]*\]")
SECTION_MARKER = re.compile(r"(?:\|\||॥)\s*[\d०-९]+\s*(?:\|\||॥)")


def attach_marks(lines: List[Line], stats: Counter) -> List[Line]:
    """Lines that hold only dandas, or only the number of the verse just closed, put back at the end of that line."""
    result: List[Line] = []
    for line in lines:
        if result:
            previous = result[-1]
            dandas = bool(DANDAS_ONLY.fullmatch(line.text))
            number = (
                bool(NUMBER_ONLY.fullmatch(line.text))
                and line.gap == "b"
                and bool(re.search(r"(?:\|\||//|॥|।।)$", previous.text))
            )
            if dandas or number:
                tight = dandas and line.text[0] in "।॥" and not previous.text.endswith(("।", "॥"))
                result[-1] = Line(
                    previous.gap, previous.text + ("" if tight else " ") + line.text, previous.after_number
                )
                stats["danda and number lines put back"] += 1
                continue
        result.append(line)
    return result


def page_blocks(lines: List[Line], wrapped: bool, stats: Counter, rules: Rules = NO_RULES) -> List[Block]:
    if not lines:
        return []
    lines = attach_marks(lines, stats)
    flags = [wrapped or bool(rules.wrapped)] * len(lines)
    if rules.by_part and not wrapped:
        for start in range(0, len(lines), WINDOW):
            part = bool(is_wrapped(lines[start : start + WINDOW]))
            flags[start : start + WINDOW] = [part] * len(flags[start : start + WINDOW])
    parts = groups(lines, flags, rules)
    if rules.marker_headings:
        cut: List[List[int]] = []
        for part in parts:
            run: List[int] = []
            for i in part:
                if SECTION_MARKER.fullmatch(lines[i].text):
                    cut += [run, [i]]
                    run = []
                else:
                    run.append(i)
            cut.append(run)
        parts = [part for part in cut if part]
    flat = len(parts) <= 1 + len(lines) // 50
    width = line_width(lines)
    blocks: List[Block] = []
    for part in parts:
        group = [lines[i] for i in part]
        if flags[part[0]]:
            blocks += _wrapped_blocks([line.text for line in group], width, rules)
        else:
            blocks += _lined_blocks(group, flat, rules)
    return blocks


# ---------------------------------------------------------------------------------------------------------------------
# Verse that was typed on one line, or run on after a double danda

NUMBER = r"[\d०-९]+(?:[.\-–,][\d०-९]+)*"
# A verse number in brackets that follows the closing double danda: "|| <2.10.1>", "॥ (१०)", "|| [4]".
AFTER_NUMBER = rf"(?:<{NUMBER}>|\({NUMBER}\)|\[{NUMBER}\])"
CLOSE = re.compile(
    rf"{DOUBLE}(?:\s*[\[(<]?{NUMBER}[\])>]?\s*{DOUBLE}|[ ]*{AFTER_NUMBER}(?!\s*{DOUBLE}))?"
)
# In verse: a numbered closing double danda with the next stanza on the same line.
RUN_ON = re.compile(
    rf"({DOUBLE} ?(?:[\d०-९]+(?:[.\-][\d०-९]+)* ?{DOUBLE}|{AFTER_NUMBER}))[ ]*(?=[^\W\d_]|[\u0904-\u0939])"
)
# Between a line closed by a double danda and a next line that opens with a number: the number is not the verse's.
OWN_LINE = "\x02"
SINGLE_DANDA = re.compile(r"(?<![|/।])(?:\|(?!\|)|।(?!।)|/(?!/))")
IAST_VOWEL = re.compile(r"ai|au|[aāiīuūṛṝḷḹeo]", re.I)
DEVA_VOWEL = re.compile(r"[\u0904-\u0914\u0960\u0961]|[\u0915-\u0939\u0958-\u095f]\u093c?(?![\u093c\u094d])")


def syllables(text: str) -> int:
    if re.search(r"[ऀ-ॿ]", text):
        return len(DEVA_VOWEL.findall(text))
    return len(IAST_VOWEL.findall(text))


def _stanza_at_end(segment: str, numbered: bool) -> Optional[Tuple[str, str, str]]:
    """Split "prose | first half | second half ||" into the prose and the two halves, if the metre shows verse."""
    close = CLOSE.search(segment)
    core, end = segment[: close.start()], segment[close.start() :]
    marks = list(SINGLE_DANDA.finditer(core.rstrip()))
    marks = [m for m in marks if m.end() < len(core.rstrip())]
    if not marks:
        return None
    middle = marks[-1]
    start = marks[-2].end() if len(marks) > 1 else 0
    first, second = core[start : middle.end()].strip(), core[middle.end() :].strip()
    if re.search(r"[.?!]\s|[;]", first + " " + second):
        return None
    a, b = syllables(first), syllables(second)
    low, high, spread = (14, 44, 2) if numbered else (15, 17, 1)
    if not (low <= a <= high and low <= b <= high and abs(a - b) <= spread):
        return None
    return core[:start].strip(), first, f"{second} {end.strip()}" if core.endswith(" ") else second + end.strip()


def split_verses(text: str, numbered_allowed: bool = True) -> List[Block]:
    """Cut a run of text into the stanzas that the metre shows and the prose around them."""
    result: List[Block] = []
    prose = ""
    position = 0
    for close in CLOSE.finditer(text):
        if close.start() < position:
            continue
        end = close.end()
        # Closing quotation marks and brackets belong to the stanza.
        while end < len(text) and text[end] in "\"”’')]":
            end += 1
        # So do dandas with nothing but dandas after them.
        if re.fullmatch(r"[\s|।॥/]*", text[end:]):
            end = len(text)
        segment = text[position:end]
        position = end
        numbered = bool(re.search(r"[\d०-९]", close.group(0)))
        stanza = None if numbered and not numbered_allowed else _stanza_at_end(segment.strip(), numbered)
        if stanza:
            before, first, second = stanza
            prose = f"{prose} {before}".strip()
            if prose:
                result.append(("prose", [prose]))
                prose = ""
            result.append(("verse", [first, second]))
        else:
            prose = f"{prose} {segment.strip()}".strip()
    prose = f"{prose} {text[position:].strip()}".strip()
    if prose:
        result.append(("prose", [prose]))
    return result


def _verse_lines(lines: List[str], stats: Counter) -> List[str]:
    """Verse lines, with a new line after a double danda that has more text after it."""
    out: List[str] = []
    for line in lines:
        divided = RUN_ON.sub("\\1\n", line).split("\n")
        stats["verse lines divided after a numbered double danda"] += len(divided) - 1
        for part in divided:
            pieces = split_verses(part)
            if len(pieces) == 1 and pieces[0][0] == "prose":
                out.append(part)
                continue
            for kind, parts in pieces:
                stats["stanzas split out of a line"] += kind == "verse"
                out.extend(parts)
    return out


def _join(lines: List[str], stats: Counter, rules: Rules = NO_RULES) -> str:
    """Wrapped lines as one, counting the words that a hyphen divided."""
    prepared: List[str] = []
    for i, line in enumerate(lines):
        following = lines[i + 1] if i + 1 < len(lines) else ""
        if hyphen_end(line) and starts_letter(following) and not divided(line, following, rules):
            # A dash: keep it, and keep join_wrapped from taking it for a divided word.
            stats["line-end dashes kept (not a divided word)"] += 1
            prepared.append(line + "\x01")
            continue
        if divided(line, following, rules):
            stats["words joined at a line-end hyphen"] += 1
            if rules.dash_book and compound(line) and line.endswith("-"):
                prepared.append(line + "\x00")  # a hyphenated compound keeps its hyphen
                continue
            if not re.search(r"(?:[^\W\d_]|[ऀ-ॣॱ-ॿ])-$", line):
                # After a combining mark, a joiner or a bracket, which join_wrapped does not see.
                prepared.append(line[:-1] + "\x00")
                continue
        if re.search(r"(?:\|\||//|॥|।।)$", line) and re.match(AFTER_NUMBER, following):
            line += OWN_LINE
        prepared.append(line)
    return readable.join_wrapped(prepared).replace("\x00 ", "").replace("\x01", "")


# ---------------------------------------------------------------------------------------------------------------------
# Headings

ORDINAL_IAST = (
    r"(?:prathama|dvitīya|tṛtīya|caturtha|pañcama|ṣaṣṭha|saptama|aṣṭama|navama|daśama|ekādaśa(?:ma)?|dvādaśa(?:ma)?|"
    r"trayodaśa(?:ma)?|caturdaśa(?:ma)?|pañcadaśa(?:ma)?|ṣoḍaśa(?:ma)?|saptadaśa(?:ma)?|aṣṭādaśa(?:ma)?|"
    r"(?:e?kona)?viṃśati(?:tama)?|(?:e?kona)?viṁśati(?:tama)?)(?:ḥ|o|aḥ|ṃ|ṁ|m|\.)?"
)
CHAPTER_IAST = (
    r"(?:adhyāyaḥ|'dhyāyaḥ|paricchedaḥ|parivartaḥ|paṭalaḥ|sargaḥ|prakaraṇam|prakaraṇaṃ|vargaḥ|binduḥ|nirdeśaḥ|"
    r"stabakaḥ|pallavaḥ|taraṅgaḥ|ullāsaḥ)"
)
ORDINAL_DEVA = (
    r"(?:प्रथम|द्वितीय|तृतीय|चतुर्थ|पञ्चम|पंचम|षष्ठ|सप्तम|अष्टम|नवम|दशम|एकादश(?:म)?|द्वादश(?:म)?|त्रयोदश(?:म)?|चतुर्दश(?:म)?|"
    r"पञ्चदश(?:म)?|षोडश(?:म)?|सप्तदश(?:म)?|अष्टादश(?:म)?|(?:ए?कोन)?विंशति(?:तम)?)(?:ः|ो|ं|म्)?"
)
CHAPTER_DEVA = r"(?:अध्यायः|परिच्छेदः|परिवर्तः|पटलः|सर्गः|प्रकरणम्|प्रकरणं|वर्गः|बिन्दुः|निर्देशः|स्तबकः|पल्लवः|तरङ्गः|उल्लासः)"
HEADING = re.compile(
    rf"(?:(?:CHAPTER|Chapter|CANTO|Canto) (?:\d+|[IVXL]+)\.?)"
    rf"|(?:(?:atha )?{ORDINAL_IAST} ?{CHAPTER_IAST}(?: ?\|{{1,2}})?)"
    rf"|(?:(?:अथ )?{ORDINAL_DEVA} ?{CHAPTER_DEVA}(?: ?[।॥]{{1,2}})?)",
    re.I,
)
COLOPHON = re.compile(r"^(?:॥|\|\|)?\s*(?:iti|इति)\b|samāpt|समाप्त", re.I)
# A closing title without "iti": "… caturthaḥ paricchedaḥ|", "… ṣaṣṭhaḥ|", "… parivartaś caturthaḥ //".
CHAPTER_END = re.compile(
    rf"\S\s+(?:{ORDINAL_IAST} ?{CHAPTER_IAST}|{ORDINAL_DEVA} ?{CHAPTER_DEVA}|"
    r"(?:prathama|dvitīya|tṛtīya|caturtha|pañcama|ṣaṣṭha|saptama|aṣṭama|navama|daśama)(?:ḥ|o)|"
    r"(?:प्रथम|द्वितीय|तृतीय|चतुर्थ|पञ्चम|षष्ठ|सप्तम|अष्टम|नवम|दशम)ः)\s*(?:\|{1,2}|//|[।॥]{1,2})?\s*$",
    re.I,
)


def _closes_chapter(line: str) -> bool:
    return bool(COLOPHON.search(line) or CHAPTER_END.search(line))


def headings(blocks: List[Block]) -> List[int]:
    """Which blocks are certainly headings of chapters: such a line alone, at the start or after a colophon."""
    found = []
    for i, (kind, lines) in enumerate(blocks):
        if len(lines) != 1 or i + 1 >= len(blocks) or not HEADING.fullmatch(lines[0]):
            continue
        before = " ".join(blocks[i - 1][1]) if i else ""
        if lines[0].lower().startswith(("chapter", "canto")) or i < 4 or _closes_chapter(before):
            found.append(i)
    return found


def part_headings(blocks: List[Block]) -> List[Block]:
    """A chapter heading that the source's breaks left inside a block, as a block of its own."""
    result: List[Block] = []
    previous = ""
    for kind, lines in blocks:
        run: List[str] = []
        for line in lines:
            if (
                len(lines) > 1
                and HEADING.fullmatch(line)
                and (line.lower().startswith(("chapter", "canto")) or _closes_chapter(previous))
            ):
                if run:
                    result.append((kind, run))
                    run = []
                result.append((kind, [line]))
            else:
                run.append(line)
            previous = line
        if run:
            result.append((kind, run))
    return result


def listed_headings(blocks: List[Block], names: Sequence[str]) -> Tuple[List[Block], List[int]]:
    """The listed lines as blocks of their own, and where they are. They are looked for one after the other."""
    waiting = list(names)
    result: List[Block] = []
    found: List[int] = []
    for kind, lines in blocks:
        run: List[str] = []
        for line in lines:
            if waiting and line.replace(OWN_LINE, "") == waiting[0]:
                waiting.pop(0)
                if run:
                    result.append((kind, run))
                    run = []
                found.append(len(result))
                result.append((kind, [line]))
            else:
                run.append(line)
        if run:
            result.append((kind, run))
    return result, found


def plain_title(text: str) -> str:
    """A title for comparison: without case, spaces and punctuation, and with one anusvāra."""
    return re.sub(r"[\s|।॥.,:;()\[\]/'’\"\-–—]+", "", text.casefold().replace("ṁ", "ṃ"))


# ---------------------------------------------------------------------------------------------------------------------


def render(
    blocks: List[Block], heading_level: int, stats: Counter, rules: Rules = NO_RULES, chapter: str = ""
) -> List[str]:
    """Markdown blocks from source blocks. ``chapter`` is the heading already written above them."""
    # Verse set on one line, and prose, first: a heading is looked for among what results.
    cut: List[Block] = []
    for kind, lines in blocks:
        if kind == "verse" and not (len(lines) == 1 and mid_punct(lines[0])):
            cut.append(("verse", _verse_lines(lines, stats)))
        else:
            pieces = split_verses(_join(lines, stats, rules), rules.numbered_prose)
            stats["stanzas split out of a line"] += sum(k == "verse" for k, _ in pieces)
            cut += pieces
    cut, listed = listed_headings(part_headings(cut), rules.headings)
    titles = {
        i for i in headings(cut) if not (chapter and plain_title(cut[i][1][0]) == plain_title(chapter))
    } | set(listed)
    stats["listed headings not found"] += len(rules.headings) - len(listed)
    out: List[str] = []
    for i, (kind, lines) in enumerate(cut):
        if i in titles:
            stats["headings promoted"] += 1
            out.append(f"{'#' * heading_level} {readable.escape(lines[0].replace(OWN_LINE, ''))}")
        elif kind == "verse" and len(lines) > 1:
            escaped: List[str] = []
            for line in lines:
                line = line.replace(OWN_LINE, "")
                escaped.append(readable.escape(line))
                if closes_stanza(line):
                    escaped.append("")  # also after "।।" and the other closings that stanzas() does not look for
            out.extend(readable.stanzas(escaped))
        else:
            # A very long paragraph is divided after a danda, but never between a verse and its number.
            text = re.sub(rf"([|।॥/]) (?={AFTER_NUMBER})", "\\1\x03", lines[0]).replace(OWN_LINE, "")
            parts = readable.paragraphs(text)
            stats["paragraphs added to very long prose"] += len(parts) - 1
            out.extend(readable.escape(part.replace("\x03", " ")) for part in parts)
    return out
