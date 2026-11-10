"""
BibTeX / BibLaTeX Bibliography Database Resolver for Author-Year Citations.
"""

import re
import os
from typing import Dict, Any, List


def parse_bib_file(bib_path: str) -> Dict[str, Dict[str, str]]:
    """Parse a .bib file into a dictionary of entry records."""
    if not os.path.exists(bib_path):
        return {}

    with open(bib_path, "r", encoding="utf-8", errors="ignore") as fh:
        text = fh.read()

    entries = {}
    pattern = re.compile(r"@([a-zA-Z]+)\s*\{\s*([^,]+),", re.IGNORECASE)
    pos = 0
    while pos < len(text):
        m = pattern.search(text, pos)
        if not m:
            break
        key = m.group(2).strip()
        start = m.end()

        # Find closing brace of entry
        depth = 1
        curr = start
        while curr < len(text) and depth > 0:
            if text[curr] == "{":
                depth += 1
            elif text[curr] == "}":
                depth -= 1
            curr += 1

        body = text[start : curr - 1]
        fields = {}
        for f_match in re.finditer(r'([a-zA-Z_]+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|"([^"]*)"|([0-9]+))', body):
            fn = f_match.group(1).lower().strip()
            fv = (f_match.group(2) or f_match.group(3) or f_match.group(4) or "").strip()
            fields[fn] = fv

        entries[key] = fields
        pos = curr

    return entries


def format_citation_short(key: str, bib_db: Dict[str, Dict[str, str]]) -> str:
    """Format a cite key into standard Harvard author-year layout: (Smith et al., 2020)."""
    if key not in bib_db:
        return f"[{key}]"

    ent = bib_db[key]
    authors_raw = ent.get("author", "")
    year = ent.get("year", ent.get("date", "n.d."))[:4]

    if not authors_raw:
        title = ent.get("title", key)
        words = title.split()[:3]
        return f"{' '.join(words)}, {year}"

    # Split authors by 'and'
    authors = [a.strip() for a in authors_raw.split(" and ") if a.strip()]
    if not authors:
        return f"{key}, {year}"

    def extract_surname(author_str: str) -> str:
        author_str = author_str.strip()
        if "," in author_str:
            return author_str.split(",")[0].strip()
        parts = author_str.split()
        return parts[-1].strip() if parts else author_str

    surnames = [extract_surname(a) for a in authors]
    # Clean LaTeX braces
    surnames = [re.sub(r"[{}]", "", s) for s in surnames]

    if len(surnames) == 1:
        return f"{surnames[0]}, {year}"
    elif len(surnames) == 2:
        return f"{surnames[0]} & {surnames[1]}, {year}"
    else:
        return f"{surnames[0]} et al., {year}"
