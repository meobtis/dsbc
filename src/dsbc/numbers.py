"""Removal of DSBC's printed page numbers, manuscript folio numbers and line numbers.

Section, verse, paragraph and list numbers are part of the text and are kept. Which numbers are page, folio or line
numbers was settled book by book from the pages themselves; the lists below are by DSBC book id, the romanised and the
Devanāgarī edition of a text together. A number whose kind is not clear is not listed, and so is kept.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Tuple


@dataclass
class Line:
    gap: str  # the source's breaks before the line (see parser.text_lines)
    text: str
    after_number: bool = False  # a page or folio number stood on its own line just before


# A number in parentheses on a line of its own, running in sequence through the book: the printed page.
PAREN_PAGES = {
    106, 262, 270, 344, 350, 459, 490, 556, 579, 580, 590, 728, 729, 730, 731, 732, 733, 734, 753, 754, 755,
    756, 757, 758, 759, 760, 761, 762, 763, 764, 765, 766, 767, 768, 769, 772, 773, 778, 779, 782, 786, 787, 790,
    791, 792, 793, 794, 795, 796, 797, 798, 801, 805, 806, 809, 810, 811, 812, 813, 814, 818, 820, 821, 824, 842,
    843, 846, 852, 853, 854, 855, 856, 860, 861, 864, 865, 866, 867, 868, 871, 873, 874, 875, 878, 881, 882, 883,
    884, 887, 888, 908, 909, 910, 911, 912, 913, 914, 915, 918, 919, 931, 932, 933, 934, 937, 938, 939, 940, 943,
    941, 942, 944, 945, 946, 947, 948, 967, 968,
}
# The same, without parentheses. (The bare numbers of 32 and 419 are section numbers.)
BARE_PAGES = {41, 144, 380, 426, 643, 883, 884}
# Books that have verse numbers in parentheses on lines of their own as well: only the numbers that are set off as
# paragraphs and count up from 1 through the book are pages.
SEQUENCE_PAGES = {850, 851}
# Single page numbers in a form the book does not otherwise use.
SINGLE_PAGES = {589: {"(२३४)"}, 959: {"29"}, 960: {"29"}}
DASH_PAGES = {723, 840}  # "-12-"
RANGE_PAGES = {809, 810}  # "(63-64)"
FOLIOS_ON_OWN_LINE = {792, 793, 794, 795}  # "82a", "82b"
LINE_NUMBERS_AT_START = {792, 793, 794, 795}  # "1." to "7.", counting the lines of each folio side
CYCLING_LINE_NUMBERS = {306, 503}  # Udayananirākaraṇam: "(2)", "[3]" inside the text, starting again on each page
BRACKETED_FOLIOS = {88, 95, 281, 291, 452, 462, 498, 507, 737, 838, 839, 898, 899}  # "[43a]", "[2B]"
PAGE_83 = {885, 886}  # a stray page number "[83]" inside a word

D = r"[\d०-९]"
# "p. 12", "(p 226)", "(p1-2)", "प्१६३" (a "p" typed in Devanāgarī): a printed page in any book.
PAGE_LINE = re.compile(
    rf"\(?\s*(?:[pP]{{1,2}}\.?|प्)\s*{D}+(?:\s*[-–]\s*{D}+)?\s*\)?|page {D}+|4p\. 452"
)
PAGE_END_NOTE = re.compile(r"\s*\bnd of page \d+(?: grosspage \d+)?(?: net)?")  # left over from "end of page"

# A mark inside a line, with the hyphens and spaces around it.
def _inline(mark: str) -> re.Pattern:
    return re.compile(rf"(?P<h1>-?)(?P<s1> *){mark}(?P<s2> *)(?P<h2>-?)")


CYCLING = _inline(r"(?:\(\s*(?:[\d०-९]{1,2}|p\.\s*[\d०-९]+)\s*\)|\[\s*[\d०-९]{1,2}\s*\])")
FOLIO = _inline(r"\[\s*[\d०-९]+\s*[abAB]\s*[\])]")
STRAY_83 = _inline(r"\[(?:83|८३)\]")
# "1. ", and twice without the full stop: "3 kaṃ", "2| maṇḍalakaṃ".
LINE_NUMBER = re.compile(r"^[1-7१-७](?:\.\s*|[|।]\s*| (?=[^\W\d_]|[\u0915-\u0939]))")


def _cut(pattern: re.Pattern, text: str, removed: List[str]) -> str:
    """Take marks out of a line, joining the word they stand in."""

    def replace(m: re.Match) -> str:
        removed.append(m.group(0).strip(" -"))
        before, after = m.string[: m.start()], m.string[m.end() :]
        if not after:
            # At the end of a line a hyphen stays, so that the word is joined to the next line.
            return "-" if m["h1"] or m["h2"] else ""
        if not before or before[-1] in "“\"'‘([":
            return ""
        if m["h1"] or m["h2"]:
            return ""
        return " " if m["s1"] or m["s2"] else ""

    return pattern.sub(replace, text)


def _standalone(book_id: int, text: str) -> bool:
    if PAGE_LINE.fullmatch(text) or text in SINGLE_PAGES.get(book_id, ()):
        return True
    if book_id in PAREN_PAGES and re.fullmatch(rf"\(\s*{D}+\s*\)", text):
        return True
    if book_id in BARE_PAGES and re.fullmatch(rf"{D}+", text):
        return True
    if book_id in DASH_PAGES and re.fullmatch(rf"-\s*{D}+\s*-", text):
        return True
    if book_id in RANGE_PAGES and re.fullmatch(rf"\(\s*{D}+\s*-\s*{D}+\s*\)", text):
        return True
    if book_id in FOLIOS_ON_OWN_LINE and re.fullmatch(rf"{D}+\s*[ab]\.?", text):
        return True
    return False


def remove_numbers(book_id: int, lines: List[Tuple[str, str]], weaker) -> Tuple[List[Line], List[str]]:
    """The lines without page, folio and line numbers, and what was removed.

    ``weaker(a, b)`` chooses the lesser of two source breaks: where a number stood on its own line, the text on either
    side of it is separated only by the lesser one.
    """
    result: List[Line] = []
    removed: List[str] = []
    pending = None  # the break before a removed line
    next_page = 1
    for gap, text in lines:
        in_sequence = False
        if book_id in SEQUENCE_PAGES and "p" in gap.lower():
            m = re.fullmatch(rf"\(\s*({D}+)\s*\)", text)
            in_sequence = bool(m) and int(m.group(1)) == next_page
            next_page += in_sequence
        if in_sequence or _standalone(book_id, text):
            removed.append(text)
            pending = gap if pending is None else weaker(pending, gap)
            continue
        if book_id in LINE_NUMBERS_AT_START:
            m = LINE_NUMBER.match(text)
            if m:
                removed.append(m.group(0).strip())
                text = text[m.end() :]
        if book_id in CYCLING_LINE_NUMBERS:
            text = _cut(CYCLING, text, removed)
        if book_id in BRACKETED_FOLIOS:
            text = _cut(FOLIO, text, removed)
        if book_id in PAGE_83:
            text = _cut(STRAY_83, text, removed)
        if "nd of page" in text:
            removed.extend(m.group(0).strip() for m in PAGE_END_NOTE.finditer(text))
            text = PAGE_END_NOTE.sub("", text)
        text = re.sub(r" {2,}", " ", text).strip()
        if not text:
            continue
        if pending is not None:
            result.append(Line(weaker(pending, gap) if result else gap, text, after_number=bool(result)))
            pending = None
        else:
            result.append(Line(gap, text))
    return result, removed
