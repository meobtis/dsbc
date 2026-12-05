import json
import logging
import re
import unicodedata
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from rich.progress import Progress

from . import itrans, layout, readable
from .config import (
    CORRECTIONS_PATH,
    HYPHENS_PATH,
    LAYOUT_PATH,
    MANIFEST_PATH,
    RAW_CONTENT_DIR,
    REPAIRS_PATH,
    SPLIT_CHAPTERS_PATH,
    TEXTS_DIR,
    TEXT_FACTS_PATH,
)
from .numbers import remove_numbers
from .parser import has_text_area, parse_content_page
from .utils import parse_category_path, sanitize_filename

logger = logging.getLogger("dsbc.converter")

# The front matter's names for the two scripts; the directories keep the longer ones.
SCRIPT_CODES = {"romanized": "iast", "devanagari": "deva"}


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def book_paths(books: List[Dict[str, Any]]) -> Dict[int, Path]:
    """Where each book with text goes, relative to texts/.

    Where two books of one category have the same title, the later one in the manifest keeps the plain name and each
    earlier one gets its book id after it, so that neither overwrites the other.
    """
    places: Dict[str, List[tuple]] = {}
    for book in books:
        if not book.get("chapters"):
            continue
        folder = Path(book.get("script", "romanized")) / Path(*parse_category_path(book.get("category_path", "")))
        slug = sanitize_filename(book.get("title", f"book_{book.get('book_id')}"))
        places.setdefault(str(folder / slug).casefold(), []).append((book["book_id"], folder, slug))
    paths: Dict[int, Path] = {}
    for same in places.values():
        for book_id, folder, slug in same[:-1]:
            paths[book_id] = folder / f"{slug} ({book_id}).md"
        book_id, folder, slug = same[-1]
        paths[book_id] = folder / f"{slug}.md"
    return paths


def book_rules(book_id: int, hyphens: Dict[str, Any], settings: Dict[str, Any]) -> layout.Rules:
    """What data/hyphens.json and data/layout.json say about one book."""

    def pairs(key: str):
        return tuple((left, right) for left, right in hyphens.get(key, {}).get(str(book_id), []))

    def listed(source: Dict[str, Any], key: str) -> bool:
        return book_id in source.get(key, [])

    return layout.Rules(
        dash_book=listed(hyphens, "dash_books"),
        dashes=pairs("dashes"),
        words=pairs("divided_words"),
        wrapped=True if listed(settings, "wrapped_books") else None,
        by_part=listed(settings, "wrapped_by_part"),
        numbered_prose=not listed(settings, "commentaries"),
        marker_headings=listed(settings, "marker_headings"),
    )


def repair_lines(lines: List[tuple], pairs: List[List[str]], unused: set) -> List[tuple]:
    """The lines of a page with the readings of data/repairs.json put right; ``unused`` loses each pair that matches."""
    result = []
    for gap, text in lines:
        for old, new in pairs:
            if old in text:
                text = text.replace(old, new)
                unused.discard(old)
        result.append((gap, text))
    return result


def convert_itrans(pages: List[List[tuple]], passages: List[List[str]], script: str, unused: set) -> List[List[tuple]]:
    """The pages with the passages that data/repairs.json lists as ITRANS written in the book's script."""
    convert = itrans.to_devanagari if script == "devanagari" else itrans.to_iast
    for first, last in passages:
        inside = False
        for page in pages:
            for i, (gap, text) in enumerate(page):
                inside = inside or first in text
                if inside:
                    page[i] = (gap, convert(text))
                    if last in text:
                        inside = False
                        unused.discard(first)
        if inside:
            raise ValueError(f"data/repairs.json: no line holds the end of the ITRANS passage {last!r}")
    return pages


def separate_work(book_id: int, settings: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The second work that data/layout.json says a book holds, to be written as a file of its own."""
    return settings.get("separate_works", {}).get(str(book_id))


def main_script(blocks: List[str]) -> Optional[str]:
    """The script that most of a book's letters are in, and a note if the other makes up a part of it."""
    text = " ".join(block for block in blocks if not block.startswith("#"))
    deva = len(re.findall(r"[\u0900-\u0963\u0971-\u097f]", text))
    latin = len(re.findall(r"[A-Za-z\u00c0-\u024f\u1e00-\u1eff]", text))
    if not deva + latin or latin <= deva:
        return None
    share = "its text is" if deva < 0.01 * (deva + latin) else "most of its text is"
    return f"DSBC lists this book under Devanāgarī, but {share} in Latin script (IAST)."


def source_edition(bibliography: Dict[str, str]) -> Optional[str]:
    """The printed edition, in one line, from DSBC's bibliographic fields; None if DSBC names none."""

    def value(key: str) -> str:
        text = readable.clean_spaces(re.sub(r"\s+", " ", str(bibliography.get(key) or "")))
        return "" if text.lower() in {"-", "n/a", "na"} else text.rstrip(" ,.;")

    editor, publisher, place, year = (value(k) for k in ("Editor", "Publisher", "Place of Publication", "Year"))
    if not (editor or publisher):
        return None
    imprint = ": ".join(x for x in (place, publisher) if x)
    parts = [value("Title"), f"ed. {editor}" if editor else "", ", ".join(x for x in (imprint, year) if x)]
    return ". ".join(x.rstrip(".") for x in parts if x) + "."


def combined_details(details: List[Dict[str, str]]) -> Dict[str, Any]:
    """The technical details of a book's chapters as one: a list only where the chapters differ."""
    combined: Dict[str, Any] = {}
    for key in dict.fromkeys(k for d in details for k in d):
        values = list(dict.fromkeys(d[key] for d in details if d.get(key) not in (None, "")))  # a chapter may leave one empty
        combined[key] = values[0] if len(values) == 1 else values or ""
    return combined


class DSBCConverter:
    """Converts downloaded raw HTML content into readable Markdown files."""

    def __init__(self, output_dir: Path = TEXTS_DIR):
        self.output_dir = output_dir
        self.stats: Counter = Counter()
        self.facts = load_json(TEXT_FACTS_PATH)
        self.corrections = load_json(CORRECTIONS_PATH).get("books", {})
        self.split_books = set(load_json(SPLIT_CHAPTERS_PATH).get("book_ids", []))
        self.hyphens = load_json(HYPHENS_PATH)
        self.settings = load_json(LAYOUT_PATH)
        self.repairs = load_json(REPAIRS_PATH).get("books", {})
        self.skipped_pages = {int(k) for k in self.settings.get("repeated_pages", {})}
        self._paths: Optional[Dict[int, Path]] = None

    def load_manifest(self) -> List[Dict[str, Any]]:
        if not MANIFEST_PATH.exists():
            raise FileNotFoundError(
                f"Manifest not found at {MANIFEST_PATH}. Run 'dsbc index' first."
            )
        return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    @property
    def paths(self) -> Dict[int, Path]:
        if self._paths is None:
            self._paths = book_paths(self.load_manifest())
        return self._paths

    def language_facts(self, book_id: int) -> Dict[str, Any]:
        """``language`` and ``buddhist`` as data/text_facts.json has them, each left out where it is not certain."""
        facts: Dict[str, Any] = {}
        other = self.facts.get("language", {}).get(str(book_id))
        if other:
            facts["language"] = other["language"]
            facts["language_note"] = other["note"]
        elif book_id not in self.facts.get("language_not_stated", []):
            facts["language"] = "sa"
        reason = self.facts.get("not_buddhist", {}).get(str(book_id))
        if reason:
            facts["buddhist"] = False
            facts["buddhist_note"] = reason
        elif book_id not in self.facts.get("buddhist_not_stated", []):
            facts["buddhist"] = True
        return facts

    def chapter_blocks(self, book_id: int, chapters: List[Dict[str, Any]], heading_level: int) -> List[List[str]]:
        """The Markdown blocks of each chapter of a book."""
        pages = []
        for chapter in chapters:
            lines, removed = remove_numbers(book_id, chapter["lines"], layout.weaker)
            self.stats["page, folio and line numbers removed"] += len(removed)
            pages.append(lines)
        # A page too short to show whether it is wrapped prose follows the rest of its book.
        decisions = [layout.is_wrapped(lines) for lines in pages]
        wrapped_lines = sum(len(p) for p, d in zip(pages, decisions) if d)
        other_lines = sum(len(p) for p, d in zip(pages, decisions) if d is False)
        usual = wrapped_lines > other_lines
        rules = book_rules(book_id, self.hyphens, self.settings)
        result = []
        for chapter, lines, decision in zip(chapters, pages, decisions):
            names = self.settings.get("headings", {}).get(str(chapter.get("content_id")), [])
            page_rules = replace(rules, headings=tuple(names)) if names else rules
            blocks = layout.page_blocks(lines, usual if decision is None else decision, self.stats, page_rules)
            result.append(
                layout.render(blocks, heading_level, self.stats, page_rules, chapter.get("title") or "")
            )
        return result

    def convert_book(
        self,
        book: Dict[str, Any],
        split_chapters: bool = False,
    ) -> Optional[Path]:
        """Convert a single book's content files into Markdown."""
        second = separate_work(book.get("book_id"), self.settings)
        if second and "work_of" not in book:
            # The book keeps its id and the work that its title names; the other is written beside it.
            others = set(second["content_ids"])
            main = [c for c in book.get("chapters", []) if c.get("content_id") not in others]
            rest = [c for c in book.get("chapters", []) if c.get("content_id") in others]
            if main and rest:
                path = self._convert(dict(book, chapters=main), split_chapters)
                if path:
                    extra = dict(
                        book,
                        book_id=second["book_id"],
                        title=rest[0]["title"],
                        chapters=rest,
                        work_of=book["book_id"],
                        bibliography={},
                    )
                    self._convert(extra, split_chapters)
                return path
        return self._convert(book, split_chapters)

    def _convert(self, book: Dict[str, Any], split_chapters: bool) -> Optional[Path]:
        """Write the file of one work: a book, or the second work that a book holds."""
        book_id = book.get("book_id")
        title = book.get("title", f"book_{book_id}")
        script = book.get("script", "romanized")
        category_path_raw = book.get("category_path", "")
        chapters_meta = book.get("chapters", [])

        if not chapters_meta:
            logger.info(f"Book {book_id} ('{title}') has no chapters. Skipping.")
            return None

        cat_parts = parse_category_path(category_path_raw)
        work_of = book.get("work_of")  # the id of the DSBC book, for the second work in it
        source_id = work_of or book_id
        if work_of:
            book_file_path = self.output_dir / self.paths[work_of].parent / f"{sanitize_filename(title)}.md"
            if book_file_path.relative_to(self.output_dir) in self.paths.values():
                book_file_path = book_file_path.with_name(f"{book_file_path.stem} ({book_id}).md")
        else:
            book_file_path = self.output_dir / self.paths[book_id]
        parsed_chapters = []
        incomplete = []
        repairs = self.repairs.get(str(book_id), {}).get("replace", [])
        passages = self.repairs.get(str(book_id), {}).get("itrans", [])
        unused = {old for old, _ in repairs} | {first for first, _ in passages}

        for ch in chapters_meta:
            c_id = ch.get("content_id")
            ch_title = ch.get("title", "")
            raw_path = RAW_CONTENT_DIR / f"{source_id}_{c_id}.html"

            if c_id in self.skipped_pages:  # a page that repeats the one before it
                continue
            html = raw_path.read_text(encoding="utf-8") if raw_path.exists() else ""
            if not has_text_area(html):
                incomplete.append(c_id)
                continue

            parsed = parse_content_page(html)

            parsed_chapters.append({
                "title": parsed["title"] or ch_title,
                "content_id": c_id,
                "url": ch.get("url", ""),
                "technical_details": parsed.get("technical_details", {}),
                "lines": list(parsed.get("lines", [])),
            })

        if incomplete:
            # Better to keep the file there is than to write a book with chapters missing from it.
            logger.error(
                f"Book {book_id} not converted: raw page(s) {incomplete} missing or incomplete; run 'dsbc scrape'."
            )
            self.stats["books not converted (a raw page is missing or incomplete)"] += 1
            return None
        if not parsed_chapters:
            return None
        convert_itrans([c["lines"] for c in parsed_chapters], passages, script, unused)
        for chapter in parsed_chapters:
            chapter["lines"] = repair_lines(chapter["lines"], repairs, unused)
        if unused:
            logger.warning(f"Book {book_id}: pairs of data/repairs.json that match nothing: {sorted(unused)}")

        # What data/corrections.json puts right in DSBC's metadata
        correction = self.corrections.get(str(book_id), {})
        listed_title = title
        title = correction.get("title", title)
        bibliography = {**(book.get("bibliography") or {}), **correction.get("bibliography", {})}

        # Build consolidated markdown file
        frontmatter: Dict[str, Any] = {
            "title": readable.clean_spaces(title),
            "script": SCRIPT_CODES[script],
            **self.language_facts(source_id),
            "category": "/".join(cat_parts),
            "category_path": category_path_raw,
            "book_id": book_id,
            "source_url": book.get("book_url", ""),
        }
        note = self.settings.get("content_notes", {}).get(str(book_id))
        if note:
            frontmatter["content_note"] = note
        if work_of:
            frontmatter["part_of_book_id"] = work_of
        if correction.get("author"):
            frontmatter["author"] = correction["author"]
        edition = source_edition(bibliography)
        if edition:
            frontmatter["source_edition"] = edition
        frontmatter["chapters_count"] = len(parsed_chapters)

        if bibliography:
            frontmatter["bibliography"] = {k: unicodedata.normalize("NFC", v) for k, v in bibliography.items()}

        details = combined_details([c["technical_details"] for c in parsed_chapters if c["technical_details"]])
        if details:
            frontmatter["technical_details"] = details

        # If book has multiple chapters, format each with level 2 header
        is_multi_chapter = len(parsed_chapters) > 1
        rendered = self.chapter_blocks(source_id, parsed_chapters, 3 if is_multi_chapter else 2)

        if not any(c["lines"] for c in parsed_chapters):
            frontmatter["no_text"] = True  # DSBC has the book's pages, but they are empty
        if script == "devanagari":
            note = main_script([b for ch_blocks in rendered for b in ch_blocks])
            if note:
                frontmatter["script"] = "iast"
                frontmatter["script_note"] = note
        if not is_multi_chapter:
            only = readable.clean_spaces(parsed_chapters[0]["title"])
            if only and layout.plain_title(only) not in (layout.plain_title(title), layout.plain_title(listed_title)):
                # The page's own title says more, or other, than the book's: "… (THIS IS A FRAGMENT)".
                keys = list(frontmatter)
                items = list(frontmatter.items())
                items.insert(keys.index("title") + 1, ("chapter_title", only))
                frontmatter = dict(items)

        blocks: List[str] = []
        for idx, (ch, ch_blocks) in enumerate(zip(parsed_chapters, rendered), start=1):
            if is_multi_chapter:
                blocks.append(f"## {readable.escape(readable.clean_spaces(ch['title'] or f'Chapter {idx}'))}")
            blocks.extend(ch_blocks)

        book_file_path.parent.mkdir(parents=True, exist_ok=True)
        book_file_path.write_text(
            readable.document(frontmatter, readable.clean_spaces(title), blocks), encoding="utf-8"
        )

        # One file per chapter as well, for the books listed in data/split_chapters.json or when asked
        if (split_chapters or book_id in self.split_books) and is_multi_chapter:
            ch_dir = book_file_path.with_suffix("")
            ch_dir.mkdir(parents=True, exist_ok=True)
            split = self.chapter_blocks(source_id, parsed_chapters, 2)
            for idx, (ch, ch_blocks) in enumerate(zip(parsed_chapters, split), start=1):
                ch_title = ch["title"]
                ch_slug = f"{idx:02d}_{sanitize_filename(ch_title or f'chapter_{idx}')}.md"
                ch_frontmatter = {
                    "title": readable.clean_spaces(title),
                    "chapter": readable.clean_spaces(ch_title),
                    "chapter_number": idx,
                    "script": frontmatter["script"],
                    **self.language_facts(source_id),
                    "book_id": book_id,
                    "content_id": ch["content_id"],
                    "source_url": ch["url"],
                }
                if edition:
                    ch_frontmatter["source_edition"] = edition
                if ch.get("technical_details"):
                    ch_frontmatter["technical_details"] = ch["technical_details"]
                (ch_dir / ch_slug).write_text(
                    readable.document(ch_frontmatter, readable.clean_spaces(ch_title or title), ch_blocks),
                    encoding="utf-8",
                )

        return book_file_path

    def convert_all(
        self,
        script_filter: str = "all",
        book_id_filter: Optional[int] = None,
        split_chapters: bool = False,
        progress: Optional[Progress] = None,
    ) -> Dict[str, Any]:
        """Convert all eligible cached books into Markdown and generate CATALOG.md."""
        books = self.load_manifest()

        if script_filter != "all":
            books = [b for b in books if b.get("script") == script_filter]

        if book_id_filter is not None:
            books = [b for b in books if b.get("book_id") == book_id_filter]

        task_id = None
        if progress:
            task_id = progress.add_task(
                f"[yellow]Converting {len(books)} books to Markdown...",
                total=len(books),
            )

        converted_paths = []
        for b in books:
            out_path = self.convert_book(b, split_chapters=split_chapters)
            if out_path:
                converted_paths.append(out_path)
            if progress and task_id is not None:
                progress.advance(task_id)

        self.generate_catalog()

        return {
            "total_books": len(books),
            "converted_books": len(converted_paths),
        }

    def generate_catalog(self):
        """Generate texts/CATALOG.md with links and metadata for all converted texts."""
        if not MANIFEST_PATH.exists():
            return

        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        catalog_lines = [
            "# Digital Sanskrit Buddhist Canon - Texts Catalog\n",
            "This catalog lists all texts digitized by the Digital Sanskrit Buddhist Canon (DSBC) project.\n",
            f"**Total Books in Canon:** {len(manifest)}\n",
            "## Table of Contents\n",
            "- [Romanized Texts](#romanized-texts)",
            "- [Devanagari Texts](#devanagari-texts)",
            "\n---\n",
        ]

        for script in ["romanized", "devanagari"]:
            script_books = [b for b in manifest if b.get("script") == script]
            catalog_lines.append(f"## {script.title()} Texts\n")
            catalog_lines.append(f"Total: {len(script_books)} texts\n")
            catalog_lines.append("| ID | Title | Category | Chapters | Link |")
            catalog_lines.append("|---|---|---|---|---|")

            for b in script_books:
                b_id = b.get("book_id", "")
                title = b.get("title", "")
                cat_path_raw = b.get("category_path", "")
                chapters = b.get("chapters", [])
                cat_parts = parse_category_path(cat_path_raw)
                rel_path = self.paths.get(b_id)
                label = readable.escape(readable.clean_spaces(title)).replace("|", "\\|")

                # Check if file exists
                file_exists = rel_path is not None and (self.output_dir / rel_path).exists()
                if file_exists:
                    link = f"[{label}]({quote(rel_path.as_posix())})"
                    head = (self.output_dir / rel_path).read_text(encoding="utf-8").split("\n---\n", 1)[0]
                    if "\nno_text: true" in head:
                        link += " *(no text at DSBC)*"
                else:
                    link = "*(not converted)*" if chapters else "*(no text at DSBC)*"

                clean_cat = "/".join(cat_parts)
                second = separate_work(b_id, self.settings)
                count = len(chapters) - (len(second["content_ids"]) if second else 0)
                catalog_lines.append(f"| {b_id} | {label} | {clean_cat} | {count} | {link} |")
                if second:
                    others = [c for c in chapters if c.get("content_id") in second["content_ids"]]
                    name = readable.clean_spaces(others[0]["title"])
                    path = rel_path.parent / f"{sanitize_filename(name)}.md"
                    if (self.output_dir / path).exists():
                        name = readable.escape(name).replace("|", "\\|")
                        catalog_lines.append(
                            f"| {second['book_id']} | {name} | {clean_cat} | {len(others)} | "
                            f"[{name}]({quote(path.as_posix())}) |"
                        )

            catalog_lines.append("\n---\n")

        catalog_path = self.output_dir / "CATALOG.md"
        catalog_path.parent.mkdir(parents=True, exist_ok=True)
        catalog_path.write_text("\n".join(catalog_lines), encoding="utf-8")
