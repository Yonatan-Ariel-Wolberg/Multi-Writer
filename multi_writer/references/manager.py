"""
Offline Reference & Citation Manager (Zotero / Mendeley functionality).
Supports BibTeX, RIS, CSL-style citation formatting, and local PDF attachment linking.
"""

import os
import re
import json
from typing import Dict, List, Optional, Any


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
        self.authors = authors or []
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
        self.tags = tags or []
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
    """Offline reference library manager supporting search, BibTeX parsing, and formatting."""

    def __init__(self, filepath: Optional[str] = None):
        self.filepath = filepath
        self.references: Dict[str, ReferenceItem] = {}
        if filepath and os.path.exists(filepath):
            self.load()

    def _tokenize(self, text: str) -> List[str]:
        return [t.lower() for t in re.findall(r'[a-zA-Z0-9_\-]+', text) if len(t) > 1]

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
        query = query.lower().strip()
        if not query:
            return self.all_items()

        if not hasattr(self, "_token_index") or not self._token_index:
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
            # Fallback substring scan
            results = []
            for ref in self.references.values():
                corpus = f"{ref.citekey} {ref.title} {' '.join(ref.authors)} {ref.year} {ref.journal}".lower()
                if query in corpus:
                    results.append(ref)
            return results

        return [self.references[k] for k in matching_keys if k in self.references]

    def import_bibtex(self, filepath_or_content: str):
        """Imports BibTeX file or raw string content."""
        content = filepath_or_content
        if os.path.isfile(filepath_or_content):
            with open(filepath_or_content, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()

        # Try pybtex first if available
        try:
            from pybtex.database import parse_string
            bib_data = parse_string(content, "bibtex")
            for key, entry in bib_data.entries.items():
                fields = entry.fields
                authors = []
                for person in entry.persons.get("author", []):
                    authors.append(str(person))
                self.add(ReferenceItem(
                    citekey=key,
                    entry_type=entry.type,
                    title=fields.get("title", ""),
                    authors=authors,
                    year=fields.get("year", ""),
                    journal=fields.get("journal", ""),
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

        # Robust pure-Python fallback regex parser
        entries = re.findall(r'@(\w+)\s*\{\s*([^,]+),((?:[^{}]|\{[^{}]*\})*)\}', content, re.DOTALL)
        for etype, key, body in entries:
            key = key.strip()
            fields = {}
            for field, val in re.findall(r'(\w+)\s*=\s*[\{"]([^"\}]*)[\}"]', body):
                fields[field.lower()] = val.strip()

            authors_str = fields.get("author", "")
            authors = [a.strip() for a in authors_str.split(" and ")] if authors_str else []

            self.add(ReferenceItem(
                citekey=key,
                entry_type=etype,
                title=fields.get("title", ""),
                authors=authors,
                year=fields.get("year", ""),
                journal=fields.get("journal", ""),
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

            # Create clean citekey
            first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "item").lower()
            citekey = f"{first_author}{year_clean}" if year_clean else f"{first_author}_{count + 1}"
            base_key = citekey
            idx = 1
            while citekey in self.references:
                citekey = f"{base_key}{chr(96 + idx)}"
                idx += 1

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
        """Imports CSL-JSON reference files exported by Zotero or Mendeley."""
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

            citekey = str(entry.get("id", "")).strip()
            if not citekey or citekey in self.references:
                first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "item").lower()
                citekey = f"{first_author}{year}" if year else f"{first_author}_{count + 1}"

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
        """Opens SQLite database with mode=ro URI to prevent locks when desktop app is open."""
        import sqlite3
        import pathlib
        try:
            uri = pathlib.Path(os.path.abspath(sqlite_path)).as_uri() + "?mode=ro"
            return sqlite3.connect(uri, uri=True)
        except Exception:
            return sqlite3.connect(sqlite_path)

    def import_zotero_sqlite(self, sqlite_path: str) -> int:
        """Directly imports libraries from Zotero local sqlite database in read-only mode."""
        if not os.path.isfile(sqlite_path):
            return 0
        conn = self._connect_sqlite_ro(sqlite_path)
        cursor = conn.cursor()
        count = 0
        try:
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}
            if "items" not in tables:
                conn.close()
                return 0

            cursor.execute("""
                SELECT i.itemID, i.key, it.typeName 
                FROM items i 
                JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
                WHERE it.typeName NOT IN ('attachment', 'note', 'annotation')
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

                citekey = fields_dict.get("citationKey", "")
                if not citekey:
                    first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "zotero").lower()
                    citekey = f"{first_author}{year}" if year else f"{first_author}_{item_key}"

                base_key = citekey
                idx = 1
                while citekey in self.references:
                    citekey = f"{base_key}{chr(96 + idx)}"
                    idx += 1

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
        except Exception:
            pass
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
                conn.close()
                return 0

            cursor.execute("""
                SELECT id, title, type, publication, year, volume, issue, pages, doi, url, abstract, citationKey
                FROM Documents
                WHERE deletionPending = 'false' OR deletionPending IS NULL
            """)
            docs = cursor.fetchall()

            for doc in docs:
                doc_id, title, dtype, pub, year, vol, iss, pgs, doi, url, abs_txt, citekey = doc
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

                if not citekey:
                    first_author = re.sub(r'[^a-zA-Z]', '', authors[0].split(",")[0] if authors else "mendeley").lower()
                    citekey = f"{first_author}{year}" if year else f"{first_author}_{doc_id}"

                base_key = citekey
                idx = 1
                while citekey in self.references:
                    citekey = f"{base_key}{chr(96 + idx)}"
                    idx += 1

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
        except Exception:
            pass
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
        with open(filepath, "w", encoding="utf-8") as f:
            for item in self.references.values():
                f.write(item.to_bibtex() + "\n\n")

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

        authors = ", ".join(ref.authors) if ref.authors else "Unknown Author"
        year = ref.year or "n.d."
        title = ref.title
        journal = ref.journal or ref.booktitle or ref.publisher
        vol = f", vol. {ref.volume}" if ref.volume else ""
        num = f", no. {ref.number}" if ref.number else ""
        pages = f", pp. {ref.pages}" if ref.pages else ""
        doi_str = f". https://doi.org/{ref.doi}" if ref.doi else ""

        s = style.lower()
        if s == "apa":
            out = f"{authors} ({year}). *{title}*."
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f", {ref.volume}"
                    if ref.number:
                        out += f"({ref.number})"
                if ref.pages:
                    out += f", {ref.pages}"
            out += doi_str
            return out
        elif s == "ieee":
            out = f"[{citekey}] {authors}, \"{title},\""
            if journal:
                out += f" *{journal}*,"
            if ref.volume:
                out += f" vol. {ref.volume},"
            if ref.pages:
                out += f" pp. {ref.pages},"
            out += f" {year}."
            return out
        elif s in ("chicago", "chicago-author-date"):
            out = f"{authors}. {year}. \"{title}.\""
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f" {ref.volume}"
                    if ref.number:
                        out += f" ({ref.number})"
                if ref.pages:
                    out += f": {ref.pages}"
            out += f".{doi_str}"
            return out
        elif s == "harvard":
            out = f"{authors} ({year}) '{title}', *{journal}*"
            if ref.volume:
                out += f", {ref.volume}"
                if ref.number:
                    out += f"({ref.number})"
            if ref.pages:
                out += f", pp. {ref.pages}"
            out += f".{doi_str}"
            return out
        elif s == "nature":
            out = f"{authors}. {title}. *{journal}*"
            if ref.volume:
                out += f" **{ref.volume}**"
            if ref.pages:
                out += f", {ref.pages}"
            out += f" ({year}).{doi_str}"
            return out
        elif s == "vancouver":
            j_clean = (journal or "").rstrip(".")
            out = f"{authors}. {title}. {j_clean}. {year}"
            if ref.volume:
                out += f";{ref.volume}"
                if ref.number:
                    out += f"({ref.number})"
            if ref.pages:
                out += f":{ref.pages}"
            out += f".{doi_str}"
            return out
        elif s == "mla":
            out = f"{authors}. \"{title}.\" *{journal}*"
            if ref.volume:
                out += f", vol. {ref.volume}"
            if ref.number:
                out += f", no. {ref.number}"
            out += f", {year}{pages}.{doi_str}"
            return out

        return f"- **{authors}** ({year}). *{title}*. {journal}."

    def generate_bibliography(self, citekeys: List[str], style: str = "apa") -> str:
        entries = []
        for k in sorted(citekeys):
            entries.append(self.format_bibliography_entry(k, style))
        return "\n\n".join(entries)

    def save(self):
        if not self.filepath:
            return
        data = {k: v.to_dict() for k, v in self.references.items()}
        with open(self.filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def load(self):
        if not self.filepath or not os.path.exists(self.filepath):
            return
        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                data = json.load(f)
                self.references = {k: ReferenceItem.from_dict(v) for k, v in data.items()}
        except Exception:
            pass
