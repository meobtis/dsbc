import re
import unicodedata
from typing import List

ILLEGAL_FS_CHARS = re.compile(r'[/\\:*?"<>|]+')
EXTRA_WHITESPACE = re.compile(r'\s+')

def sanitize_filename(name: str, max_length: int = 120) -> str:
    """Sanitize string for safe use in file/folder names across Mac/Linux/Windows.

    Preserves Devanagari and Sanskrit diacritics (IAST), while removing illegal filesystem
    characters.
    """
    if not name:
        return "untitled"
    # Unicode NFC normalization
    name = unicodedata.normalize("NFC", name)
    # Replace illegal filesystem chars
    name = ILLEGAL_FS_CHARS.sub("_", name)
    # Collapse whitespace
    name = EXTRA_WHITESPACE.sub(" ", name).strip(". ")
    if len(name) > max_length:
        name = name[:max_length].rstrip(". _")
    return name or "untitled"


def parse_category_path(raw_category: str) -> List[str]:
    """Parse 'Romanized » śāstrapiṭaka » abhidharma' into list of clean directory parts.

    Skips the root script element ('Romanized' or 'देवनागरी') since that is handled
    as the top-level directory.
    """
    if not raw_category:
        return ["uncategorized"]
    parts = [p.strip() for p in raw_category.split("»") if p.strip()]
    if not parts:
        return ["uncategorized"]
    # If the first part is 'Romanized' or 'देवनागरी', return the rest
    if parts[0].lower() in {"romanized", "देवनागरी"}:
        parts = parts[1:]
    return [sanitize_filename(p) for p in parts] if parts else ["general"]
