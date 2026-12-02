import re
import unicodedata
from html import unescape
from typing import Any, Dict, List, Tuple

from bs4 import BeautifulSoup

from .readable import clean_spaces


def parse_master_list(html: str, script_name: str) -> List[Dict[str, Any]]:
    """Parse the browse-by-list HTML table into a list of book dictionaries."""
    soup = BeautifulSoup(html, "html.parser")
    table = soup.find("table")
    if not table:
        return []

    books = []
    rows = table.find_all("tr")[1:]  # Skip header
    for r in rows:
        tds = r.find_all("td")
        if len(tds) < 2:
            continue
        link = tds[0].find("a")
        if not link:
            continue

        book_url = link.get("href", "").strip()
        book_title = link.get_text(strip=True)

        # Extract book ID from URL (e.g. /canon-text/book/800)
        m = re.search(r"/book/(\d+)", book_url)
        book_id = int(m.group(1)) if m else None

        category_path = tds[1].get_text(strip=True)

        books.append({
            "book_id": book_id,
            "title": book_title,
            "book_url": book_url,
            "category_path": category_path,
            "script": script_name,
        })

    return books


def parse_book_page(html: str) -> Dict[str, Any]:
    """Parse a /canon-text/book/<id> page to extract metadata and chapter/content links."""
    soup = BeautifulSoup(html, "html.parser")

    # Title
    title_el = soup.find("h3", class_="abour")
    title = title_el.get_text(strip=True) if title_el else ""

    # Bibliographic info in title-info
    biblio: Dict[str, str] = {}
    ti = soup.find("div", class_="title-info")
    if ti:
        for li in ti.find_all("li"):
            week = li.find("span", class_="week")
            hours = li.find("div", class_="hours") or li.find("a")
            if week and hours:
                k = week.get_text(strip=True).rstrip(":")
                v = hours.get_text(strip=True)
                if k:
                    biblio[k] = v

    # Chapters table
    chapters = []
    table = soup.find("table")
    if table:
        for tr in table.find_all("tr")[1:]:
            tds = tr.find_all("td")
            if len(tds) >= 2:
                a = tds[1].find("a")
                if a:
                    sn = tds[0].get_text(strip=True)
                    ch_title = a.get_text(strip=True)
                    ch_url = a.get("href", "").strip()
                    m = re.search(r"/content/(\d+)/(\d+)", ch_url)
                    content_id = int(m.group(2)) if m else None
                    chapters.append({
                        "sn": sn,
                        "title": ch_title,
                        "url": ch_url,
                        "content_id": content_id,
                    })

    return {
        "title": title,
        "bibliography": biblio,
        "chapters": chapters,
    }


def parse_content_page(html: str) -> Dict[str, Any]:
    """Parse a /canon-text/content/<book_id>/<content_id> page."""
    soup = BeautifulSoup(html, "html.parser")
    ns = soup.find("div", class_="news-section")
    if not ns:
        return {
            "title": "",
            "technical_details": {},
            "lines": [],
        }

    # Chapter / section title
    title_el = ns.find("h3", class_="abour")
    title = fix_characters(title_el.get_text(strip=True)) if title_el else ""

    # Technical details
    tech_details: Dict[str, str] = {}
    ti = ns.find("div", class_="title-info")
    if ti:
        for li in ti.find_all("li"):
            week = li.find("span", class_="week")
            hours = li.find("div", class_="hours") or li.find("a")
            if week and hours:
                k = week.get_text(strip=True).rstrip(":")
                # Clean up newlines or extra spaces in field labels
                k = re.sub(r"\s+", " ", k)
                v = hours.get_text(strip=True)
                if k:
                    tech_details[k] = v

    return {
        "title": title,
        "technical_details": tech_details,
        "lines": text_lines(html),
    }


# The HTML that DSBC's pages really use inside a text. Anything else in angle brackets is the editor's own
# (``<na>``, ``<adhivāsayet>``, ``<ii-2>``) and is part of the text.
HTML_TAG = re.compile(
    r"<(/?)(br|p|div|span|i|b|o:p|relin-btn|center|pre)(?=[\s/>])(?:\"[^\"]*\"|'[^']*'|[^'\">])*>", re.I
)
BLOCK_TAGS = {"p": ("p", "P"), "pre": ("p", "P"), "center": ("p", "P"), "div": ("d", "D")}
TEXT_START = "<!-- end of title information -->"
TEXT_END = '<div class="callout large secondary mycallout">'
# One passage where an editor saved "<yathā: "tena ... kṛtaṁ</p>" as a tag with a list of attributes.
# The last "attributes" hold a "<" of their own ("kṛtaṁ<"), so only ">" ends the tag.
BROKEN_TAG = re.compile(r'<(yathā:) ((?:[^\s>]+="" )*[^\s>]+="")></yathā:>')


def _repair_broken_tag(m: re.Match) -> str:
    words = re.findall(r'([^\s=]+)=""', m.group(2))
    if words[-2:] != ["kṛtaṁ<", "p"]:
        return m.group(0)
    return f"&lt;{m.group(1)} " + " ".join(words[:-2] + ["kṛtaṁ"]) + "</p>"


# DSBC's pages carry three characters of a legacy font (URW Palladio ITU) in Unicode's private-use area. What they
# stand for is settled from the words they stand in and from the other script's edition of the same book:
#   U+F141  candrabindu: the Devanāgarī editions have U+0901 in the same places ("hūm̐").
#   U+F157  an r: the Devanāgarī editions have U+0931 (र with a nukta) in the same places ("pūrva", "krodha"). Between
#           a consonant and another consonant (not y or r), or before a full stop, it is the vowel ṛ ("kṛṣṇa", "pṛ.");
#           two together are one such letter ("gṛha", "śruṇotu").
#   U+F148  k: "mantrākṣarāṇi", "yakṣāś", "yuṣmākaṁ".
CANDRABINDU = "\uf141"
LEGACY_R = re.compile("\uf157+")
LEGACY_K = "\uf148"
_CONSONANTS = "bcdghjklmnpstvyñśṣṭḍṇṅḻḷ"
DEVANAGARI_LETTER = re.compile("[\u0900-\u097f]")


def _legacy_r(m: re.Match) -> str:
    before = m.string[m.start() - 1 : m.start()]
    after = m.string[m.end() : m.end() + 1]
    if DEVANAGARI_LETTER.match(before):
        return "\u0931" * len(m.group(0))
    consonant_before = bool(before) and before.lower() in _CONSONANTS + "r"
    consonant_after = after == "." or (bool(after) and after.lower() in _CONSONANTS.replace("y", "") + "ṃṁḥ")
    return "ṛ" if consonant_before and consonant_after else "r"


def _candrabindu(m: re.Match) -> str:
    before = m.group(1)
    if DEVANAGARI_LETTER.match(before):
        return before + "ँ"
    if before in ("m", "M", "ṁ", "ṃ"):  # the m is already there: "om" + mark is "om̐", not "omm̐"
        return ("M" if before == "M" else "m") + "̐"
    if before in tuple("lyvLYV"):  # a nasalised semivowel ("vidvāl̐ likhati", "kiy̐ hyaḥ")
        return before + "̐"
    return before + "m̐"


def fix_characters(text: str) -> str:
    """The source's text with its private-use and double-encoded characters put right."""
    text = text.replace("â€¦", "…")  # an ellipsis saved as UTF-8 read as Windows-1252
    if CANDRABINDU in text:
        text = re.sub("(.?)" + CANDRABINDU, _candrabindu, text)
    text = LEGACY_R.sub(_legacy_r, text).replace(LEGACY_K, "k")
    if "\u00ad" in text:
        # A soft hyphen is invisible: at a line end it divides a word, anywhere else it says nothing.
        text = re.sub("\u00ad\\s*$", "-", text)
        text = text.replace("\u00ad", "")
    return unicodedata.normalize("NFC", text)


def has_text_area(html: str) -> bool:
    """Whether a content page is whole: it has the markers that enclose its text (which may be empty)."""
    start = html.find(TEXT_START)
    return start >= 0 and html.find(TEXT_END, start) >= 0


def text_lines(html: str) -> List[Tuple[str, str]]:
    """The lines of a content page's text, each with the breaks that precede it in the source.

    A break is "b" for ``<br>``, "p"/"P" for the start/end of a paragraph and "d"/"D" for the start/end of
    a division. Source newlines are only spaces, as in a browser.
    """
    start = html.find(TEXT_START)
    end = html.find(TEXT_END, start)
    if start < 0 or end < 0:
        return []
    body = BROKEN_TAG.sub(_repair_broken_tag, html[start + len(TEXT_START) : end])

    lines: List[Tuple[str, str]] = []
    gap: List[str] = []
    buffer: List[str] = []

    def flush() -> None:
        text = unescape("".join(buffer))
        buffer.clear()
        # Closing "tags" of the editor's angle brackets were added by whatever saved the page.
        text = re.sub(r"</(?:na|ii-\d+|yathā:|adhivāsayet)>", "", text) if "</" in text else text
        text = clean_spaces(fix_characters(clean_spaces(re.sub(r"\s+", " ", text))))
        if text:
            lines.append(("".join(gap), text))
            gap.clear()

    position = 0
    for tag in HTML_TAG.finditer(body):
        buffer.append(body[position : tag.start()])
        position = tag.end()
        closing, name = tag.group(1), tag.group(2).lower()
        if name == "br":
            flush()
            gap.append("b")
        elif name in BLOCK_TAGS:
            flush()
            gap.append(BLOCK_TAGS[name][bool(closing)])
    buffer.append(body[position:])
    flush()
    return lines
