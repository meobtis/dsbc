import json
import logging
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from rich.progress import Progress

from . import layout, readable
from .config import MANIFEST_PATH, RAW_CONTENT_DIR, SPLIT_CHAPTERS_PATH, TEXTS_DIR, TEXT_FACTS_PATH
from .numbers import remove_numbers
from .parser import parse_content_page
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


def source_edition(bibliography: Dict[str, str]) -> Optional[str]:
    """The printed edition, in one line, from DSBC's bibliographic fields; None if DSBC names none."""

    def value(key: str) -> str:
        text = re.sub(r"\s+", " ", str(bibliography.get(key) or "")).strip()
        return "" if text.lower() in {"-", "n/a", "na"} else text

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
        values = list(dict.fromkeys(d[key] for d in details if key in d))
        combined[key] = values[0] if len(values) == 1 else values
    return combined


class DSBCConverter:
    """Converts downloaded raw HTML content into readable Markdown files."""

    def __init__(self, output_dir: Path = TEXTS_DIR):
        self.output_dir = output_dir
        self.stats: Counter = Counter()
        self.facts = load_json(TEXT_FACTS_PATH)
        self.split_books = set(load_json(SPLIT_CHAPTERS_PATH).get("book_ids", []))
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
        """``language`` and ``buddhist``, left out for the books listed in data/text_facts.json as not certain."""
        facts: Dict[str, Any] = {}
        if book_id not in self.facts.get("language_not_stated", []):
            facts["language"] = "sa"
        if book_id not in self.facts.get("buddhist_not_stated", []):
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
        result = []
        for lines, decision in zip(pages, decisions):
            blocks = layout.page_blocks(lines, usual if decision is None else decision, self.stats)
            result.append(layout.render(blocks, heading_level, self.stats))
        return result

    def convert_book(
        self,
        book: Dict[str, Any],
        split_chapters: bool = False,
    ) -> Optional[Path]:
        """Convert a single book's content files into Markdown."""
        book_id = book.get("book_id")
        title = book.get("title", f"book_{book_id}")
        script = book.get("script", "romanized")
        category_path_raw = book.get("category_path", "")
        chapters_meta = book.get("chapters", [])

        if not chapters_meta:
            logger.info(f"Book {book_id} ('{title}') has no chapters. Skipping.")
            return None

        cat_parts = parse_category_path(category_path_raw)
        book_file_path = self.output_dir / self.paths[book_id]
        parsed_chapters = []

        for ch in chapters_meta:
            c_id = ch.get("content_id")
            ch_title = ch.get("title", "")
            raw_path = RAW_CONTENT_DIR / f"{book_id}_{c_id}.html"

            if not raw_path.exists():
                logger.warning(f"Missing raw HTML for book {book_id} content {c_id}")
                continue

            parsed = parse_content_page(raw_path.read_text(encoding="utf-8"))

            parsed_chapters.append({
                "title": parsed["title"] or ch_title,
                "content_id": c_id,
                "url": ch.get("url", ""),
                "technical_details": parsed.get("technical_details", {}),
                "lines": parsed.get("lines", []),
            })

        if not parsed_chapters:
            return None

        # Build consolidated markdown file
        frontmatter: Dict[str, Any] = {
            "title": title,
            "script": SCRIPT_CODES[script],
            **self.language_facts(book_id),
            "category": "/".join(cat_parts),
            "category_path": category_path_raw,
            "book_id": book_id,
            "source_url": book.get("book_url", ""),
        }
        edition = source_edition(book.get("bibliography") or {})
        if edition:
            frontmatter["source_edition"] = edition
        frontmatter["chapters_count"] = len(parsed_chapters)

        if book.get("bibliography"):
            frontmatter["bibliography"] = book["bibliography"]

        details = combined_details([c["technical_details"] for c in parsed_chapters if c["technical_details"]])
        if details:
            frontmatter["technical_details"] = details

        # If book has multiple chapters, format each with level 2 header
        is_multi_chapter = len(parsed_chapters) > 1
        rendered = self.chapter_blocks(book_id, parsed_chapters, 3 if is_multi_chapter else 2)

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
            split = self.chapter_blocks(book_id, parsed_chapters, 2)
            for idx, (ch, ch_blocks) in enumerate(zip(parsed_chapters, split), start=1):
                ch_title = ch["title"]
                ch_slug = f"{idx:02d}_{sanitize_filename(ch_title or f'chapter_{idx}')}.md"
                ch_frontmatter = {
                    "title": title,
                    "chapter": ch_title,
                    "chapter_number": idx,
                    "script": SCRIPT_CODES[script],
                    **self.language_facts(book_id),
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
                link = f"[{label}]({quote(rel_path.as_posix())})" if file_exists else "*(not yet scraped)*"

                clean_cat = "/".join(cat_parts)
                catalog_lines.append(
                    f"| {b_id} | {label} | {clean_cat} | {len(chapters)} | {link} |"
                )

            catalog_lines.append("\n---\n")

        catalog_path = self.output_dir / "CATALOG.md"
        catalog_path.parent.mkdir(parents=True, exist_ok=True)
        catalog_path.write_text("\n".join(catalog_lines), encoding="utf-8")
