"""
Offline Reference & Citation Manager (Zotero / Mendeley functionality).
Supports BibTeX, RIS, CSL-JSON, Zotero/Mendeley read-only SQLite import,
atomic JSON persistence, and APA/IEEE/Chicago/Harvard/Nature/Vancouver/MLA formatting.
"""

import os
import re
import json
import logging
from typing import Dict, List, Optional, Any, Tuple
from ..core.recovery import atomic_write

logger = logging.getLogger(__name__)


class ReferenceItem:
    def __init__(self, citekey: str, entry_type: str = "article",
                 title: str = "", authors: Optional[List[str]] = None,
                 year: str = "", journal: str = "", booktitle: str = "",
                 publisher: str = "", volume: str = "", number: str = "",
                 pages: str = "", doi: str = "", url: str = "",
                 abstract: str = "", tags: Optional[List[str]] = None,
                 pdf_path: str = "", notes: str = ""):
        self.citekey = citekey
        self.entry_type = entry_type.lower()
        self.title = title
        self.authors = list(authors) if authors else []
        self.year = str(year)
        self.journal = journal
        self.booktitle = booktitle
        self.publisher = publisher
        self.volume = volume
        self.number = number
        self.pages = pages
        self.doi = doi
        self.url = url
        self.abstract = abstract
        self.tags = list(tags) if tags else []
        self.pdf_path = pdf_path
        self.notes = notes

    @property
    def authors_display(self) -> str:
        if not self.authors:
            return "Unknown"
        if len(self.authors) == 1:
            return self.authors[0]
        if len(self.authors) == 2:
            return f"{self.authors[0]} and {self.authors[1]}"
        return f"{self.authors[0]} et al."

    def to_dict(self) -> Dict[str, Any]:
        return {
            "citekey": self.citekey,
            "entry_type": self.entry_type,
            "title": self.title,
            "authors": self.authors,
            "year": self.year,
            "journal": self.journal,
            "booktitle": self.booktitle,
            "publisher": self.publisher,
            "volume": self.volume,
            "number": self.number,
            "pages": self.pages,
            "doi": self.doi,
            "url": self.url,
            "abstract": self.abstract,
            "tags": self.tags,
            "pdf_path": self.pdf_path,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ReferenceItem":
        return cls(
            citekey=data.get("citekey", ""),
            entry_type=data.get("entry_type", "article"),
            title=data.get("title", ""),
            authors=data.get("authors", []),
            year=str(data.get("year", "")),
            journal=data.get("journal", ""),
            booktitle=data.get("booktitle", ""),
            publisher=data.get("publisher", ""),
            volume=data.get("volume", ""),
            number=data.get("number", ""),
            pages=data.get("pages", ""),
            doi=data.get("doi", ""),
            url=data.get("url", ""),
            abstract=data.get("abstract", ""),
            tags=data.get("tags", []),
            pdf_path=data.get("pdf_path", ""),
            notes=data.get("notes", ""),
        )

    def to_bibtex(self) -> str:
        """Converts item to BibTeX entry string."""
        lines = [f"@{self.entry_type}{{{self.citekey},"]
        if self.title:
            lines.append(f"  title = {{{self.title}}},")
        if self.authors:
            lines.append(f"  author = {{{' and '.join(self.authors)}}},")
        if self.year:
            lines.append(f"  year = {{{self.year}}},")
        if self.journal:
            lines.append(f"  journal = {{{self.journal}}},")
        if self.booktitle:
            lines.append(f"  booktitle = {{{self.booktitle}}},")
        if self.publisher:
            lines.append(f"  publisher = {{{self.publisher}}},")
        if self.volume:
            lines.append(f"  volume = {{{self.volume}}},")
        if self.number:
            lines.append(f"  number = {{{self.number}}},")
        if self.pages:
            lines.append(f"  pages = {{{self.pages}}},")
        if self.doi:
            lines.append(f"  doi = {{{self.doi}}},")
        if self.url:
            lines.append(f"  url = {{{self.url}}},")
        lines.append("}")
        return "\n".join(lines)


class ReferenceManager:
    """Offline reference library manager supporting search, BibTeX/RIS/CSL-JSON/Zotero import, and citation formatting."""

    def __init__(self, filepath: Optional[str] = None):
        self.filepath = filepath
        self.references: Dict[str, ReferenceItem] = {}
        self._token_index: Dict[str, set] = {}
        if filepath and os.path.exists(filepath):
            self.load()

    @staticmethod
    def _alpha_suffix(n: int) -> str:
        """Bijective base-26 suffix for citekey collisions: 1->'a', 26->'z', 27->'aa', 52->'az', 702->'zz'."""
        if n <= 0:
            return ""
        chars = []
        while n > 0:
            n, rem = divmod(n - 1, 26)
            chars.append(chr(ord('a') + rem))
        return "".join(reversed(chars))

    def _make_unique_citekey(self, base_key: str) -> str:
        """Returns a collision-free BibTeX-safe citekey using a..z, aa..zz suffixes beyond 26."""
        clean_base = re.sub(r'[^a-zA-Z0-9_\-:.]+', '', (base_key or "").strip()) or "ref"
        if clean_base not in self.references:
            return clean_base
        idx = 1
        while True:
            candidate = f"{clean_base}{self._alpha_suffix(idx)}"
            if candidate not in self.references:
                return candidate
            idx += 1

    @staticmethod
    def _clean_doi(doi: str) -> str:
        """Strips redundant URL/doi: prefixes to obtain bare DOI identifier."""
        clean = (doi or "").strip()
        if not clean:
            return ""
        return re.sub(r'^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)', '', clean, flags=re.IGNORECASE).strip()

    @classmethod
    def _format_doi_url(cls, doi: str) -> str:
        """Formats DOI as a single canonical https://doi.org/... URL without double-prefixing."""
        bare = cls._clean_doi(doi)
        return f"https://doi.org/{bare}" if bare else ""

    @staticmethod
    def _author_surname(author: str) -> str:
        """Extracts surname for sorting ('Last, First' -> 'Last'; 'First Last' -> 'Last')."""
        a = (author or "").strip()
        if not a:
            return ""
        if "," in a:
            return a.split(",", 1)[0].strip()
        parts = a.split()
        return parts[-1].strip() if parts else a

    @staticmethod
    def _format_authors_apa(authors: List[str]) -> str:
        if not authors:
            return "Unknown Author"
        if len(authors) == 1:
            return authors[0]
        if len(authors) == 2:
            return f"{authors[0]}, & {authors[1]}"
        return ", ".join(authors[:-1]) + f", & {authors[-1]}"

    @staticmethod
    def _format_authors_ieee(authors: List[str]) -> str:
        if not authors:
            return "Unknown Author"
        if len(authors) == 1:
            return authors[0]
        if len(authors) == 2:
            return f"{authors[0]} and {authors[1]}"
        return ", ".join(authors[:-1]) + f", and {authors[-1]}"

    def _tokenize(self, text: str) -> List[str]:
        return [t.lower() for t in re.findall(r'[a-zA-Z0-9_\-]+', text or "") if len(t) > 1]

    def _index_item(self, item: ReferenceItem):
        if not hasattr(self, "_token_index"):
            self._token_index = {}
        tokens = set()
        tokens.update(self._tokenize(item.citekey))
        tokens.update(self._tokenize(item.title))
        tokens.update(self._tokenize(" ".join(item.authors)))
        tokens.update(self._tokenize(item.year))
        tokens.update(self._tokenize(item.journal or item.booktitle or item.publisher))
        tokens.update(self._tokenize(" ".join(item.tags)))
        for tok in tokens:
            if tok not in self._token_index:
                self._token_index[tok] = set()
            self._token_index[tok].add(item.citekey)

    def _build_index(self):
        self._token_index = {}
        for item in self.references.values():
            self._index_item(item)

    def add(self, item: ReferenceItem):
        if item.citekey in self.references:
            # Remove stale tokens for overwritten key before re-indexing
            for s in self._token_index.values():
                s.discard(item.citekey)
        self.references[item.citekey] = item
        self._index_item(item)

    def remove(self, citekey: str):
        if citekey in self.references:
            del self.references[citekey]
            if hasattr(self, "_token_index"):
                for s in self._token_index.values():
                    s.discard(citekey)

    def get(self, citekey: str) -> Optional[ReferenceItem]:
        return self.references.get(citekey)

    def all_items(self) -> List[ReferenceItem]:
        return list(self.references.values())

    def search(self, query: str) -> List[ReferenceItem]:
        query = (query or "").lower().strip()
        if not query:
            return self.all_items()

        if not hasattr(self, "_token_index") or (self.references and not self._token_index):
            self._build_index()

        q_tokens = self._tokenize(query)
        if not q_tokens:
            return self.all_items()

        matching_keys = None
        for q_tok in q_tokens:
            tok_keys = set()
            if q_tok in self._token_index:
                tok_keys.update(self._token_index[q_tok])
            for indexed_tok, keys in self._token_index.items():
                if indexed_tok.startswith(q_tok):
                    tok_keys.update(keys)

            if matching_keys is None:
                matching_keys = tok_keys
            else:
                matching_keys = matching_keys & tok_keys

        if not matching_keys:
            results = []
            for ref in self.references.values():
                corpus = f"{ref.citekey} {ref.title} {' '.join(ref.authors)} {ref.year} {ref.journal}".lower()
                if query in corpus:
                    results.append(ref)
            return results

        return [self.references[k] for k in matching_keys if k in self.references]

    @staticmethod
    def _parse_bibtex_fallback(content: str) -> List[Tuple[str, str, Dict[str, str]]]:
        """
        Pure-Python balanced-brace BibTeX parser supporting nested braces (`{DNA}`),
        quoted strings, and unquoted numeric values (`year = 2023`).
        """
        parsed: List[Tuple[str, str, Dict[str, str]]] = []
        i = 0
        n = len(content)
        while i < n:
            at_idx = content.find("@", i)
            if at_idx < 0:
                break
            m_hdr = re.match(r'@([A-Za-z]+)\s*([{(])', content[at_idx:])
            if not m_hdr:
                i = at_idx + 1
                continue
            etype = m_hdr.group(1).lower()
            open_ch = m_hdr.group(2)
            close_ch = "}" if open_ch == "{" else ")"
            body_start = at_idx + m_hdr.end()

            # Walk balanced braces/parens to locate end of entry
            depth = 1
            j = body_start
            while j < n and depth > 0:
                ch = content[j]
                if ch == "\\" and j + 1 < n:
                    j += 2
                    continue
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                j += 1

            raw_entry = content[body_start:j - 1] if depth == 0 else content[body_start:]
            i = j

            if etype in ("comment", "preamble", "string"):
                continue

            comma_idx = raw_entry.find(",")
            if comma_idx < 0:
                continue
            key = raw_entry[:comma_idx].strip()
            body = raw_entry[comma_idx + 1:]

            fields: Dict[str, str] = {}
            k = 0
            blen = len(body)
            while k < blen:
                while k < blen and body[k] in " \t\r\n,":
                    k += 1
                if k >= blen:
                    break
                m_fld = re.match(r'([A-Za-z0-9_\-]+)\s*=\s*', body[k:])
                if not m_fld:
                    k += 1
                    continue
                fname = m_fld.group(1).lower()
                k += m_fld.end()
                if k >= blen:
                    break

                if body[k] == "{":
                    fdepth = 1
                    k += 1
                    val_start = k
                    while k < blen and fdepth > 0:
                        if body[k] == "\\" and k + 1 < blen:
                            k += 2
                            continue
                        if body[k] == "{":
                            fdepth += 1
                        elif body[k] == "}":
                            fdepth -= 1
                        k += 1
                    val = body[val_start:k - 1] if fdepth == 0 else body[val_start:]
                elif body[k] == '"':
                    k += 1
                    val_start = k
                    while k < blen:
                        if body[k] == "\\" and k + 1 < blen:
                            k += 2
                            continue
                        if body[k] == '"':
                            break
                        k += 1
                    val = body[val_start:k]
                    k += 1
                else:
                    val_start = k
                    while k < blen and body[k] not in ",\r\n}":
                        k += 1
                    val = body[val_start:k]

                fields[fname] = val.strip()

            parsed.append((etype, key, fields))
        return parsed

    def import_bibtex(self, filepath_or_content: str):
        """Imports BibTeX file or raw string content."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        try:
            from pybtex.database import parse_string
            bib_data = parse_string(content, "bibtex")
            for key, entry in bib_data.entries.items():
                fields = entry.fields
                authors = [str(person) for person in entry.persons.get("author", [])]
                self.add(ReferenceItem(
                    citekey=key,
                    entry_type=entry.type,
                    title=fields.get("title", ""),
                    authors=authors,
                    year=fields.get("year", fields.get("date", "")),
                    journal=fields.get("journal", fields.get("journaltitle", "")),
                    booktitle=fields.get("booktitle", ""),
                    publisher=fields.get("publisher", ""),
                    volume=fields.get("volume", ""),
                    number=fields.get("number", ""),
                    pages=fields.get("pages", ""),
                    doi=fields.get("doi", ""),
                    url=fields.get("url", ""),
                    abstract=fields.get("abstract", "")
                ))
            return
        except Exception:
            pass

        for etype, key, fields in self._parse_bibtex_fallback(content):
            authors_str = fields.get("author", "")
            authors = [a.strip() for a in re.split(r'\s+and\s+', authors_str) if a.strip()] if authors_str else []
            self.add(ReferenceItem(
                citekey=key,
                entry_type=etype,
                title=fields.get("title", ""),
                authors=authors,
                year=fields.get("year", fields.get("date", "")),
                journal=fields.get("journal", fields.get("journaltitle", "")),
                booktitle=fields.get("booktitle", ""),
                publisher=fields.get("publisher", ""),
                volume=fields.get("volume", ""),
                number=fields.get("number", ""),
                pages=fields.get("pages", ""),
                doi=fields.get("doi", ""),
                url=fields.get("url", ""),
                abstract=fields.get("abstract", "")
            ))

    def import_ris(self, filepath_or_content: str) -> int:
        """Imports RIS reference files exported by Zotero, Mendeley, or EndNote."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        records = content.split("ER  -")
        count = 0
        for rec in records:
            if not rec.strip():
                continue
            fields = {}
            authors = []
            tags = []
            for line in rec.splitlines():
                line = line.strip()
                if len(line) >= 6 and line[2:6] == "  - ":
                    tag = line[:2]
                    val = line[6:].strip()
                    if tag in {"AU", "A1", "A2"}:
                        authors.append(val)
                    elif tag == "KW":
                        tags.append(val)
                    elif tag not in fields:
                        fields[tag] = val

            title = fields.get("TI") or fields.get("T1", "")
            if not title and not authors:
                continue

            year = fields.get("PY") or fields.get("Y1", "")
            m_year = re.search(r'\b(19\d\d|20\d\d)\b', year)
            year_clean = m_year.group(1) if m_year else year

            first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "item").lower() or "item"
            base_key = f"{first_author}{year_clean}" if year_clean else f"{first_author}_{count + 1}"
            citekey = self._make_unique_citekey(base_key)

            journal = fields.get("JO") or fields.get("JF") or fields.get("T2", "")
            item = ReferenceItem(
                citekey=citekey,
                entry_type="article" if fields.get("TY") in {"JOUR", "ELEC"} else "book",
                title=title,
                authors=authors,
                year=year_clean,
                journal=journal,
                volume=fields.get("VL", ""),
                number=fields.get("IS", ""),
                pages=f"{fields.get('SP', '')}-{fields.get('EP', '')}".strip("-"),
                doi=fields.get("DO", ""),
                url=fields.get("UR", ""),
                abstract=fields.get("AB") or fields.get("N2", ""),
                tags=tags
            )
            self.add(item)
            count += 1
        return count

    def import_csl_json(self, filepath_or_content: str) -> int:
        """Imports CSL-JSON reference files with collision-safe citekey disambiguation."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        try:
            data = json.loads(content)
        except Exception:
            return 0

        if isinstance(data, dict):
            data = [data]

        count = 0
        for entry in data:
            if not isinstance(entry, dict):
                continue
            authors = []
            for author in entry.get("author", []):
                if isinstance(author, dict):
                    given = author.get("given", "")
                    family = author.get("family", "")
                    if family and given:
                        authors.append(f"{family}, {given}")
                    elif family:
                        authors.append(family)
                    elif author.get("literal"):
                        authors.append(author["literal"])
                elif isinstance(author, str):
                    authors.append(author)

            year = ""
            issued = entry.get("issued", {})
            if isinstance(issued, dict):
                date_parts = issued.get("date-parts", [[]])
                if date_parts and date_parts[0]:
                    year = str(date_parts[0][0])
            elif isinstance(issued, (str, int)):
                year = str(issued)

            raw_id = str(entry.get("id", "")).strip()
            if not raw_id:
                first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "item").lower() or "item"
                raw_id = f"{first_author}{year}" if year else f"{first_author}_{count + 1}"

            # Always disambiguate collisions so existing references are never silently overwritten
            citekey = self._make_unique_citekey(raw_id)

            item = ReferenceItem(
                citekey=citekey,
                entry_type=str(entry.get("type", "article")),
                title=str(entry.get("title", "")),
                authors=authors,
                year=year,
                journal=str(entry.get("container-title", "")),
                publisher=str(entry.get("publisher", "")),
                volume=str(entry.get("volume", "")),
                number=str(entry.get("issue", "")),
                pages=str(entry.get("page", "")),
                doi=str(entry.get("DOI", "")),
                url=str(entry.get("URL", "")),
                abstract=str(entry.get("abstract", ""))
            )
            self.add(item)
            count += 1
        return count

    @staticmethod
    def _connect_sqlite_ro(sqlite_path: str):
        """Opens SQLite database strictly in read-only URI mode (never falls back to read-write)."""
        import sqlite3
        import pathlib
        base_uri = pathlib.Path(os.path.abspath(sqlite_path)).as_uri()
        try:
            return sqlite3.connect(base_uri + "?mode=ro", uri=True)
        except sqlite3.Error:
            return sqlite3.connect(base_uri + "?mode=ro&immutable=1", uri=True)

    def import_zotero_sqlite(self, sqlite_path: str) -> int:
        """Directly imports libraries from Zotero local sqlite database in read-only mode, excluding deletedItems."""
        if not os.path.isfile(sqlite_path):
            return 0
        conn = self._connect_sqlite_ro(sqlite_path)
        cursor = conn.cursor()
        count = 0
        try:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            if "items" not in tables:
                return 0

            deleted_clause = (
                "AND i.itemID NOT IN (SELECT itemID FROM deletedItems)"
                if "deletedItems" in tables else ""
            )
            cursor.execute(f"""
                SELECT i.itemID, i.key, it.typeName
                FROM items i
                JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
                WHERE it.typeName NOT IN ('attachment', 'note', 'annotation')
                {deleted_clause}
            """)
            items_meta = cursor.fetchall()

            for item_id, item_key, type_name in items_meta:
                fields_dict = {}
                if "itemData" in tables and "fields" in tables and "itemDataValues" in tables:
                    cursor.execute("""
                        SELECT f.fieldName, v.value
                        FROM itemData d
                        JOIN fields f ON d.fieldID = f.fieldID
                        JOIN itemDataValues v ON d.valueID = v.valueID
                        WHERE d.itemID = ?
                    """, (item_id,))
                    for f_name, f_val in cursor.fetchall():
                        fields_dict[f_name] = f_val

                authors = []
                if "itemCreators" in tables and "creatorData" in tables:
                    cursor.execute("""
                        SELECT c.lastName, c.firstName
                        FROM itemCreators ic
                        JOIN creatorData c ON ic.creatorID = c.creatorID
                        WHERE ic.itemID = ?
                        ORDER BY ic.orderIndex
                    """, (item_id,))
                    for last, first in cursor.fetchall():
                        if last and first:
                            authors.append(f"{last}, {first}")
                        elif last:
                            authors.append(last)

                title = fields_dict.get("title", "")
                if not title and not authors:
                    continue

                year_raw = fields_dict.get("date", "")
                m_year = re.search(r'\b(19\d\d|20\d\d)\b', year_raw)
                year = m_year.group(1) if m_year else year_raw

                base_key = fields_dict.get("citationKey", "")
                if not base_key:
                    first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "zotero").lower() or "zotero"
                    base_key = f"{first_author}{year}" if year else f"{first_author}_{item_key}"

                citekey = self._make_unique_citekey(base_key)

                ref_item = ReferenceItem(
                    citekey=citekey,
                    entry_type=type_name,
                    title=title,
                    authors=authors,
                    year=year,
                    journal=fields_dict.get("publicationTitle", ""),
                    volume=fields_dict.get("volume", ""),
                    number=fields_dict.get("issue", ""),
                    pages=fields_dict.get("pages", ""),
                    doi=fields_dict.get("DOI", ""),
                    url=fields_dict.get("url", ""),
                    abstract=fields_dict.get("abstractNote", "")
                )
                self.add(ref_item)
                count += 1
        except Exception as exc:
            logger.warning("Zotero SQLite import encountered error: %s", exc)
        finally:
            conn.close()
        return count

    def import_mendeley_sqlite(self, sqlite_path: str) -> int:
        """Directly imports libraries from Mendeley Desktop sqlite database in read-only mode."""
        if not os.path.isfile(sqlite_path):
            return 0
        conn = self._connect_sqlite_ro(sqlite_path)
        cursor = conn.cursor()
        count = 0
        try:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            if "Documents" not in tables:
                return 0

            cursor.execute("""
                SELECT id, title, type, publication, year, volume, issue, pages, doi, url, abstract, citationKey
                FROM Documents
                WHERE deletionPending = 'false' OR deletionPending IS NULL
            """)
            docs = cursor.fetchall()

            for doc in docs:
                doc_id, title, dtype, pub, year, vol, iss, pgs, doi, url, abs_txt, raw_key = doc
                authors = []
                if "DocumentContributors" in tables:
                    cursor.execute("""
                        SELECT lastName, firstNames
                        FROM DocumentContributors
                        WHERE documentId = ?
                        ORDER BY id
                    """, (doc_id,))
                    for last, first in cursor.fetchall():
                        if last and first:
                            authors.append(f"{last}, {first}")
                        elif last:
                            authors.append(last)

                if not title and not authors:
                    continue

                base_key = raw_key
                if not base_key:
                    first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "mendeley").lower() or "mendeley"
                    base_key = f"{first_author}{year}" if year else f"{first_author}_{doc_id}"

                citekey = self._make_unique_citekey(base_key)

                self.add(ReferenceItem(
                    citekey=citekey,
                    entry_type=dtype or "article",
                    title=title or "",
                    authors=authors,
                    year=str(year) if year else "",
                    journal=pub or "",
                    volume=str(vol) if vol else "",
                    number=str(iss) if iss else "",
                    pages=str(pgs) if pgs else "",
                    doi=doi or "",
                    url=url or "",
                    abstract=abs_txt or ""
                ))
                count += 1
        except Exception as exc:
            logger.warning("Mendeley SQLite import encountered error: %s", exc)
        finally:
            conn.close()
        return count

    @classmethod
    def auto_detect_zotero_sqlite(cls) -> Optional[str]:
        """Auto-detects default local Zotero SQLite database path across OSes."""
        import platform
        import glob
        home = os.path.expanduser("~")
        candidates = [
            os.path.join(home, "Zotero", "zotero.sqlite"),
        ]
        sys_name = platform.system()
        if sys_name == "Windows":
            appdata = os.environ.get("APPDATA", "")
            if appdata:
                candidates.extend(glob.glob(os.path.join(appdata, "Zotero", "Zotero", "Profiles", "*", "zotero", "zotero.sqlite")))
        elif sys_name == "Darwin":
            candidates.extend(glob.glob(os.path.join(home, "Library", "Application Support", "Zotero", "Profiles", "*", "zotero", "zotero.sqlite")))
        else:
            candidates.extend(glob.glob(os.path.join(home, ".zotero", "zotero", "*", "zotero.sqlite")))

        for p in candidates:
            if os.path.isfile(p):
                return p
        return None

    def import_auto(self, filepath: str) -> int:
        """Automatically detects format (.bib, .ris, .json, .sqlite) and imports."""
        if not os.path.isfile(filepath):
            return 0
        ext = os.path.splitext(filepath)[1].lower()
        if ext == ".bib":
            before = len(self.references)
            self.import_bibtex(filepath)
            return len(self.references) - before
        elif ext == ".ris":
            return self.import_ris(filepath)
        elif ext == ".json":
            return self.import_csl_json(filepath)
        elif ext == ".sqlite":
            c = self.import_zotero_sqlite(filepath)
            if c == 0:
                c = self.import_mendeley_sqlite(filepath)
            return c
        return 0

    def export_bibtex(self, filepath: str):
        content = "".join(item.to_bibtex() + "\n\n" for item in self.references.values())
        atomic_write(filepath, content)

    def format_citation(self, citekey: str, style: str = "apa") -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[@{citekey}]"

        first_author = ref.authors[0].split(",")[0] if ref.authors else "Anonymous"
        year = ref.year or "n.d."
        s = style.lower()

        if s == "apa":
            if len(ref.authors) > 2:
                return f"({first_author} et al., {year})"
            elif len(ref.authors) == 2:
                second = ref.authors[1].split(",")[0]
                return f"({first_author} & {second}, {year})"
            return f"({first_author}, {year})"
        elif s == "ieee":
            return f"[{citekey}]"
        elif s in ("chicago", "chicago-author-date"):
            return f"({first_author} {year})"
        elif s == "harvard":
            if len(ref.authors) > 2:
                return f"({first_author} et al. {year})"
            return f"({first_author}, {year})"
        elif s in ("nature", "vancouver"):
            return f"[{citekey}]"
        elif s == "mla":
            return f"({first_author})"
        return f"[@{citekey}]"

    def format_bibliography_entry(self, citekey: str, style: str = "apa") -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[{citekey}] (Reference missing)"

        authors_comma = ", ".join(ref.authors) if ref.authors else "Unknown Author"
        authors_apa = self._format_authors_apa(ref.authors)
        authors_ieee = self._format_authors_ieee(ref.authors)
        year = ref.year or "n.d."
        title = (ref.title or "").strip()
        title_clean = title.rstrip(".")
        journal = (ref.journal or ref.booktitle or ref.publisher or "").strip()
        pages = f", pp. {ref.pages}" if ref.pages else ""
        doi_url = self._format_doi_url(ref.doi)
        bare_doi = self._clean_doi(ref.doi)
        doi_suffix = f" {doi_url}" if doi_url else ""

        s = style.lower()
        if s == "apa":
            is_book = ref.entry_type in ("book", "inbook", "thesis", "phdthesis", "mastersthesis")
            title_part = f"*{title_clean}*." if is_book else f"{title_clean}."
            out = f"{authors_apa} ({year}). {title_part}"
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f", *{ref.volume}*"
                    if ref.number:
                        out += f"({ref.number})"
                if ref.pages:
                    out += f", {ref.pages}"
                out += "."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "ieee":
            out = f"[{citekey}] {authors_ieee}, \"{title_clean},\""
            if journal:
                out += f" *{journal}*,"
            if ref.volume:
                out += f" vol. {ref.volume},"
            if ref.number:
                out += f" no. {ref.number},"
            if ref.pages:
                out += f" pp. {ref.pages},"
            out += f" {year}."
            if bare_doi:
                out += f" doi: {bare_doi}."
            return out

        elif s in ("chicago", "chicago-author-date"):
            out = f"{authors_comma}. {year}. \"{title_clean}.\""
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f" {ref.volume}"
                    if ref.number:
                        out += f" ({ref.number})"
                if ref.pages:
                    out += f": {ref.pages}"
                out += "."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "harvard":
            out = f"{authors_comma} ({year}) '{title_clean}', *{journal}*"
            if ref.volume:
                out += f", {ref.volume}"
                if ref.number:
                    out += f"({ref.number})"
            if ref.pages:
                out += f", pp. {ref.pages}"
            out += "."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "nature":
            out = f"{authors_comma}. {title_clean}. *{journal}*"
            if ref.volume:
                out += f" **{ref.volume}**"
            if ref.pages:
                out += f", {ref.pages}"
            out += f" ({year})."
            if doi_url:
                out += f" {doi_url}"
            return out

        elif s == "vancouver":
            j_clean = journal.rstrip(".")
            out = f"{authors_comma}. {title_clean}. {j_clean}. {year}"
            if ref.volume:
                out += f";{ref.volume}"
                if ref.number:
                    out += f"({ref.number})"
            if ref.pages:
                out += f":{ref.pages}"
            out += "."
            if doi_url:
                out += f" doi:{bare_doi}"
            return out

        elif s == "mla":
            out = f"{authors_comma}. \"{title_clean}.\" *{journal}*"
            if ref.volume:
                out += f", vol. {ref.volume}"
            if ref.number:
                out += f", no. {ref.number}"
            out += f", {year}{pages}."
            if doi_url:
                out += f" {doi_url}"
            return out

        return f"- **{authors_comma}** ({year}). {title_clean}. *{journal}*.{doi_suffix}"

    def generate_bibliography(self, citekeys: List[str], style: str = "apa") -> str:
        """
        Generates a formatted bibliography.
        Author-date styles (APA, Harvard, Chicago, MLA) are sorted alphabetically by
        first-author surname, then year, then title.
        Numbered styles (IEEE, Vancouver, Nature) preserve citation appearance order.
        """
        s = style.lower()
        unique_keys = list(dict.fromkeys(citekeys))

        if s in ("ieee", "vancouver", "nature"):
            ordered_keys = unique_keys
        else:
            def _author_sort_key(k: str):
                ref = self.get(k)
                if not ref:
                    return ("zzzz", "", "", k.lower())
                surname = self._author_surname(ref.authors[0]).lower() if ref.authors else "zzzz"
                return (surname, ref.year or "", (ref.title or "").lower(), k.lower())

            ordered_keys = sorted(unique_keys, key=_author_sort_key)

        entries = [self.format_bibliography_entry(k, style) for k in ordered_keys]
        return "\n\n".join(entries)

    def save(self):
        if not self.filepath:
            return
        data = {k: v.to_dict() for k, v in self.references.items()}
        atomic_write(self.filepath, json.dumps(data, indent=2))

    def load(self):
        self.references = {}
        self._token_index = {}
        if not self.filepath or not os.path.exists(self.filepath):
            return
        if os.path.getsize(self.filepath) == 0:
            return
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self.references = {k: ReferenceItem.from_dict(v) for k, v in data.items()}
            self._build_index()
        except Exception as exc:
            logger.warning("Failed to load references from %s: %s", self.filepath, exc)
            self._build_index()
