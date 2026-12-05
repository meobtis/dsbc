import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn

from .client import DSBCClient
from .config import (
    DEVANAGARI_LIST_URL,
    EXTRA_BOOKS_PATH,
    MANIFEST_PATH,
    RAW_BOOKS_DIR,
    RAW_DIR,
    ROMANIZED_LIST_URL,
)
from .parser import parse_book_page, parse_master_list

logger = logging.getLogger("dsbc.indexer")


class DSBCIndexer:
    """Builds a deterministic manifest of all texts, categories, and chapters in the DSBC canon."""

    def __init__(self, client: DSBCClient):
        self.client = client

    async def fetch_master_lists(self, script_filter: str = "all", force: bool = False) -> List[Dict[str, Any]]:
        """Fetch and parse top-level book lists for Romanized and Devanagari."""
        books = []

        if script_filter in {"all", "romanized"}:
            cache_path = RAW_DIR / "browse_by_list_romanized.html"
            html = await self.client.fetch(ROMANIZED_LIST_URL, cache_path=cache_path, force=force)
            books.extend(self.listed_books(html, "romanized"))

        if script_filter in {"all", "devanagari"}:
            cache_path = RAW_DIR / "browse_by_list_devanagari.html"
            html = await self.client.fetch(DEVANAGARI_LIST_URL, cache_path=cache_path, force=force)
            books.extend(self.listed_books(html, "devanagari"))

        return books

    @staticmethod
    def listed_books(html: str, script_name: str) -> List[Dict[str, Any]]:
        """The books of one of DSBC's two lists. A page without any (an error page) stops the run."""
        books = parse_master_list(html, script_name=script_name)
        if not books:
            raise RuntimeError(
                f"DSBC's {script_name} book list is empty or unreadable; data/manifest.json is left as it is."
            )
        return books

    async def index_book(self, book_info: Dict[str, Any], force: bool = False) -> Dict[str, Any]:
        """Fetch book page and enrich with bibliography and chapter list."""
        book_id = book_info.get("book_id")
        book_url = book_info.get("book_url")

        if not book_id or not book_url:
            return {**book_info, "bibliography": {}, "chapters": []}

        cache_path = RAW_BOOKS_DIR / f"{book_id}.html"
        try:
            html = await self.client.fetch(book_url, cache_path=cache_path, force=force)
            details = parse_book_page(html)
            if not (details.get("title") or details.get("bibliography") or details.get("chapters")):
                raise ValueError("the page is not a book page (empty or an error page)")
            return {
                **book_info,
                "title": details.get("title") or book_info.get("title", ""),
                "bibliography": details.get("bibliography", {}),
                "chapters": details.get("chapters", []),
            }
        except Exception as e:
            logger.error(f"Failed to index book {book_id}: {e}")
            return {
                **book_info,
                "bibliography": {},
                "chapters": [],
                "error": str(e),
            }

    async def build_manifest(
        self,
        script_filter: str = "all",
        limit: Optional[int] = None,
        force: bool = False,
        progress: Optional[Progress] = None,
    ) -> List[Dict[str, Any]]:
        """Crawl the canon index and save to data/manifest.json.

        Books that were not asked for (``--script``, ``--limit``) or could not be fetched keep the entry they have.
        """
        existing: Dict[int, Dict[str, Any]] = {}
        if MANIFEST_PATH.exists():
            existing = {b["book_id"]: b for b in json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))}
        books = await self.fetch_master_lists(script_filter=script_filter, force=force)
        if limit:
            books = books[:limit]
        elif EXTRA_BOOKS_PATH.exists():
            # Books that DSBC serves but leaves out of its lists.
            listed = {b["book_id"] for b in books}
            extra = json.loads(EXTRA_BOOKS_PATH.read_text(encoding="utf-8"))["books"]
            books += [
                b for b in extra
                if b["book_id"] not in listed and script_filter in {"all", b["script"]}
            ]

        task_id = None
        if progress:
            task_id = progress.add_task(
                f"[cyan]Indexing {len(books)} books...", total=len(books)
            )

        async def worker(book: Dict[str, Any]):
            res = await self.index_book(book, force=force)
            if progress and task_id is not None:
                progress.advance(task_id)
            return res

        fetched = await asyncio.gather(*(worker(b) for b in books))

        partial = bool(limit) or script_filter != "all"
        result = dict(existing) if partial else {}
        for book in fetched:
            if "error" not in book:
                result[book["book_id"]] = book
            elif book["book_id"] in existing:
                result[book["book_id"]] = existing[book["book_id"]]
            else:
                logger.error(f"Book {book['book_id']} is left out of the manifest: {book['error']}")
        enriched_books = list(result.values())

        # Sort deterministically by script then book_id
        enriched_books.sort(key=lambda b: (b.get("script", ""), b.get("book_id", 0)))

        MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
        MANIFEST_PATH.write_text(
            json.dumps(enriched_books, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        return enriched_books
