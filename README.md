# Digital Sanskrit Buddhist Canon (DSBC) Scraper & Markdown Converter

A deterministic, high-performance toolkit to crawl, scrape, and convert the entire [Digital Sanskrit Buddhist Canon (DSBC)](https://www.dsbcproject.org) into formatted Markdown files.

Built with Python and designed to run with [`uv`](https://docs.astral.sh/uv/).

---

## 1. Project Review: https://www.dsbcproject.org

The **Digital Sanskrit Buddhist Canon (DSBC)** is an ambitious project initiated by the University of the West (Rosemead, CA) and the Nagarjuna Institute of Buddhist Studies (Kathmandu, Nepal) to digitize the extant Sanskrit Buddhist canon.

### Site Architecture & Taxonomy

- **Dual-Script Master Corpus:**
  - **Romanized (IAST):** 486 digitized texts available via `/canon-text/browse-by-list/1`.
  - **Devanāgarī:** 475 digitized texts available via `/canon-text/browse-by-list/77`.
  - **Total corpus:** 965 indexed books containing **3,083 distinct chapters/sections**: the 961 of the two lists, and books 1 to 4 (the romanised Aśokāvadāna, Avadānakalpalatā, Avadānaśataka and Divyāvadāna), which DSBC serves but leaves out of its lists; see [`data/extra_books.json`](data/extra_books.json). 60 books have no text: 58 entries without any chapter, and books 102 and 467, whose pages are empty.
- **Piṭaka Hierarchy:**
  - *Sūtrapiṭaka / सूत्रपिटक* (Avadāna, Dhāraṇī, Jātaka, Mahāyānasūtra, Prajñāpāramitā, etc.)
  - *Śāstrapiṭaka / शास्त्रपिटक* (Abhidharma, Madhyamaka, Yogācāra, Pramāṇa, Tantra commentaries, Stotras, etc.)
  - *Vinayapiṭaka / विनयपिटक*
- **Technical Quirks & Scraping Considerations:**
  1. **Header Filtering:** The server returns `406 Not Acceptable` if modern browser `Accept` and `User-Agent` headers are not provided.
  2. **Cloudflare Protection:** Rate limiting and DDoS protection are active; concurrency must be managed with keep-alive connection pooling and exponential backoff retry.
  3. **Inconsistent HTML Formatting:** Some texts wrap verse lines in `<p>` tags with empty `<p><br/></p>` paragraph separators (e.g. book 800), while others use raw text nodes interspersed with `<br/>` tags inside Foundation framework `div.news-section` containers (e.g. book 7). Word export artifacts (`o:p`, `MsoNormal`) and boilerplate strings (`end of title information`) are present.
  4. **Verse & Prose Structure:** Verses end with double dandas (`|| 1 ||` or `॥१॥`), while half-verses (pādas) end with single dandas (`|` or `।`) or commas.

---

## 2. Tool Architecture

The scraper is organized as a three-stage deterministic pipeline:

```mermaid
flowchart LR
    A["DSBC Website<br/>(dsbcproject.org)"] -->|1. Index| B["data/manifest.json<br/>& data/raw/books/*.html"]
    B -->|2. Scrape| C["data/raw/content/*.html<br/>(Local Cache)"]
    C -->|3. Convert| D["texts/<br/>(Formatted Markdown)"]
```

1. **Indexer (`dsbc index`):**
   - Fetches the master indices for Romanized and Devanagari texts.
   - Visits all 965 book pages to extract chapter links (`/canon-text/content/<book_id>/<content_id>`) and bibliographic metadata (Editor, Publisher, Year, etc.).
   - Outputs a deterministic manifest to `data/manifest.json`.
   - Caches book pages locally so indexing is 100% resumable and repeatable.

2. **Scraper (`dsbc scrape`):**
   - Reads `data/manifest.json` and downloads every chapter HTML page.
   - Caches raw HTML in `data/raw/content/<book_id>_<content_id>.html`.
   - Resumable: skips already downloaded files. If interrupted, simply re-run.
   - Built on `httpx` async I/O with concurrency controls and exponential backoff.

3. **Converter (`dsbc convert`):**
   - Parses the cached HTML files offline without network dependencies.
   - Lays out paragraphs and verse from the source's own line breaks, and leaves out page, folio and line numbers
     (see [Conversion](#conversion)).
   - Injects YAML frontmatter with book ID, URLs, categorization, and technical metadata (input date, proofreader, parallel edition, etc.).
   - Emits structured files to `texts/<script>/<pitaka>/<category>/<book>.md`.
   - Generates/updates `texts/CATALOG.md` with links to all converted texts.

---

## 3. Quick Start (via `uv`)

Prerequisites: [`uv`](https://docs.astral.sh/uv/) installed on macOS/Linux.

### Install dependencies
```bash
uv sync
```

### Check repository status
```bash
uv run dsbc info
```

### Run the full pipeline (Index → Scrape → Convert)
To index, download, and convert all 965 books:
```bash
uv run dsbc all
```

---

## 4. CLI Usage & Commands

### 1. Index the Canon Catalog
Builds or updates `data/manifest.json`:
```bash
# Index all 965 books across Romanized and Devanagari (concurrency 10 takes ~30 seconds)
uv run dsbc index --concurrency 10

# Index only Romanized books
uv run dsbc index --script romanized

# Index only Devanagari books
uv run dsbc index --script devanagari

# Test index on first 10 books
uv run dsbc index --limit 10
```

`index` also adds the books of [`data/extra_books.json`](data/extra_books.json). With `--script` or `--limit` it
updates only those books and keeps the rest of the manifest; a book that cannot be fetched keeps its entry. `--force`
fetches the book lists again too.

### 2. Scrape Raw Content Pages
Downloads content pages into `data/raw/content/` (fully resumable):
```bash
# Scrape all content pages across the entire canon
uv run dsbc scrape --concurrency 8

# Scrape only Romanized or Devanagari texts
uv run dsbc scrape --script romanized
uv run dsbc scrape --script devanagari

# Scrape a specific book by ID
uv run dsbc scrape --book-id 7
uv run dsbc scrape --book-id 367

# Test scrape on the first 20 pages
uv run dsbc scrape --limit 20
```

### 3. Convert Cached Pages to Markdown
Parses cached HTML and writes clean Markdown to `texts/`:
```bash
# Convert all downloaded texts
uv run dsbc convert

# Convert only Romanized or Devanagari
uv run dsbc convert --script romanized
uv run dsbc convert --script devanagari

# Convert a specific book
uv run dsbc convert --book-id 7

# Also output individual chapter files into subfolders (the books in data/split_chapters.json always have them)
uv run dsbc convert --split-chapters
```

---

### 4. Transliterate Devanāgarī books that have no romanised version

Most Devanāgarī books in DSBC also exist in a romanised (IAST) edition, which was keyed in separately. For those listed
in [`data/transliterate.json`](data/transliterate.json), which have no converted romanised edition,
`dsbc transliterate` writes an IAST version with [Aksharamukha](https://www.aksharamukha.com/python):

```bash
uv run dsbc transliterate              # the books listed in data/transliterate.json
uv run dsbc transliterate --book-id 364
```

The files go to `texts/romanized/<category>/`, listed in [`texts/TRANSLITERATED.md`](texts/TRANSLITERATED.md). They are
**machine transliterations**, and the Devanāgarī book remains the authoritative text. The front matter says so
(`transliterated_from`, `transliteration`), and gives the book id as `<id>-iast`. Only Devanāgarī characters are
transliterated (and each line is escaped again for Markdown), so the structure of the file is unchanged. Conventions: dandas `।` `॥` are written `|` `||` (not
Aksharamukha's `.` `..`), and a nukta is dropped, because in Sanskrit texts it is a typing artefact (`स्फ़ुट` is
*sphuṭa*, not "sfuṭa"; `ऱ` is *r*). `ळ` is written *ḻ*, as in DSBC's romanised books. To check that Aksharamukha follows the IAST of DSBC's own romanised editions, run
`uv run python scripts/compare_translit.py`: over the 393 pairs of books with the same title in both scripts (books 1 to
4 among them), the median agreement is 0.9996 word for word, ignoring spelling of nasals and punctuation; 360 pairs
agree in 99% of words or more, and 13 in less than 95%.

The project pins Python 3.12, because Aksharamukha 2.3 does not run on Python 3.14 or later.

## 5. Output Format & Directory Layout

### Directory Hierarchy

```
texts/
├── CATALOG.md                                 # Full catalog index with links
├── romanized/
│   ├── sūtrapiṭaka/
│   │   ├── avadāna/
│   │   │   └── Svayambhū purāṇa.md
│   │   └── ...
│   ├── śāstrapiṭaka/
│   │   ├── yoginītantraṭīkā/
│   │   │   └── Tattvajñānasaṁsiddhiṭīkā.md
│   │   └── ...
│   └── vinayapiṭaka/
└── devanagari/
    ├── सूत्रपिटक/
    │   └── अवदान/
    │       └── स्वयम्भूपुराण.md
    └── ...
```

### Markdown File Structure

Each converted Markdown file starts with YAML frontmatter:

```markdown
---
title: Tattvajñānasaṁsiddhiṭīkā
script: iast
language: sa
buddhist: true
category: śāstrapiṭaka/yoginītantraṭīkā
category_path: Romanized»śāstrapiṭaka»yoginītantraṭīkā
book_id: 800
source_url: https://www.dsbcproject.org/canon-text/book/800
source_edition: …                          # where DSBC names an editor or publisher
chapters_count: 1
bibliography:
  Title: Tattvajñānasaṁsiddhiṭīkā
  Editor: Jnanacandra
  Publisher: '-'
  Place of Publication: '-'
  Year: '-'
technical_details:
  Text Version: Romanized
  Input Personnel: Milan Shakya
  Input Date: '2018'
  Proof Reader: Miroj Shakya
  Supplier: Nagarjuna Institute of Buddhist Studies
  Sponsor: University of the West
---

# Tattvajñānasaṁsiddhiṭīkā

praoṃ namaḥ śrībhagavatyai vajravārāhyai ||

ānandāmbudhimaṇḍanādupagatā sambuddhalakṣmīrasau |  
sarvākāraguṇānvitā jagadadhadhvā ntaughavidhvaṃsinī ||

jyotirjñānanidhedhṛtiḥ smṛtinidheḥ śāntirmanīṣānidheḥ |  
pāyādvajravirāsinī bhagavatī lokatrayaṃ durgateḥ || 1 ||
```

---

## Markdown layout

The files are written to be read as they stand, in the same way in every MEOBTIS source repository:

- A title, headings for chapters and sections, one paragraph per line, and one verse line per line with a blank line
  between stanzas.
- Section and verse numbers are kept. Line numbers, printed page numbers and manuscript folio numbers are left out;
  cite from the printed edition or the source.
- Words divided at a line end are joined; a dash that introduces a quotation at a line end is kept.
- Ordinary Markdown: signs in the text that Markdown would read as markup are escaped with a backslash.

## Conversion

```bash
uv run dsbc convert && uv run dsbc transliterate
```

Both commands work offline from `data/raw`, and running them again changes nothing. Specific to this repository:

- **Paragraphs and verse** come from DSBC's own line and paragraph breaks ([`layout.py`](src/dsbc/layout.py)). Pages
  whose prose was wrapped at a fixed width have their lines joined; lengths are measured as IAST would write them, so
  that both scripts of a book are treated alike. A double danda with more text after it starts a new stanza only where
  it is numbered, with half-verses of verse length (not in the prose of the listed commentaries), or where two
  half-verses of matching length show verse. A verse number in `<>`, `()` or `[]` after the double danda stays with its
  verse. A hyphen between two verse lines is kept. Very long paragraphs are divided after a danda. A line becomes a
  chapter heading only where it is certainly one.
- **Hyphens at line ends** ([`data/hyphens.json`](data/hyphens.json)): in most books they divide words; in the books
  listed there they are mostly the dash before a quotation. Single cases are listed pair by pair.
- **Layout of particular books** ([`data/layout.json`](data/layout.json)): wrapped pages, commentaries, headings for
  parts of a page that belong to another text, pages that repeat another (left out), books holding two works (the
  second is written as `<id>-2`), and the `content_note` that says what a file holds where that differs from its title.
- **Numbers** ([`numbers.py`](src/dsbc/numbers.py)): printed page numbers (`p. 12`, `(p 226)`, `-12-`, and the
  sequences of bare or bracketed numbers listed there book by book), folio numbers (`[43a]`, `82a`) and the line
  numbers of Amoghapāśakalparāja VI–VII and Udayananirākaraṇam are left out. Where it is not clear what a number
  counts, it is kept.
- **Characters** ([`parser.py`](src/dsbc/parser.py)): three private-use characters of a legacy font are replaced
  (U+F141 by *m̐*, U+F157 by *r*, or *ṛ* between consonants, U+F148 by *k*), a double-encoded ellipsis is repaired and
  soft hyphens are resolved.
- **Garbled readings** ([`data/repairs.json`](data/repairs.json)): in books 2 and 4 (Vaidya's editions of the
  Avadānakalpalatā and the Divyāvadāna) *ġ* and a few garbled words are put right from GRETIL's e-text of the same
  edition, each pair listed there with its evidence. Passages that DSBC's pages hold in ASCII (ITRANS) romanisation
  (books 229, 480, 751, 752) are written in the script of the book ([`itrans.py`](src/dsbc/itrans.py)).
- **Editorial angle brackets** such as `<na>` or `<adhivāsayet>` are normalised to Unicode `⟨...⟩` so Markdown never mistakes them for HTML.
- **Front matter**: `language: sa` and `buddhist: true` unless [`data/text_facts.json`](data/text_facts.json) says
  otherwise (`language: mixed` with `language_note`, `buddhist: false` with `buddhist_note`). Further keys where they
  apply: `chapter_title` (a one-chapter book whose page has another title), `script_note` (a book listed under
  Devanāgarī whose text is in IAST; its `script` is `iast`), `no_text` (DSBC's pages are empty), `content_note`,
  `part_of_book_id`.
- **Corrections** ([`data/corrections.json`](data/corrections.json)): titles, authors named only in a colophon and
  bibliographic fields that DSBC has wrong, by book id, each with its evidence. File names do not change.
- A book with a raw page missing or incomplete is not rewritten.
- Where two books of one category have the same title, the earlier one in DSBC's list has its book id in the file name.
- [`data/split_chapters.json`](data/split_chapters.json) lists the books also written one file per chapter.
- [`readable.py`](src/dsbc/readable.py) holds the Markdown rules shared with the other MEOBTIS source repositories.
