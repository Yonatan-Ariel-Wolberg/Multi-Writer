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

    def add(self, item: ReferenceItem):
        self.references[item.citekey] = item

    def remove(self, citekey: str):
        if citekey in self.references:
            del self.references[citekey]

    def get(self, citekey: str) -> Optional[ReferenceItem]:
        return self.references.get(citekey)

    def all_items(self) -> List[ReferenceItem]:
        return list(self.references.values())

    def search(self, query: str) -> List[ReferenceItem]:
        query = query.lower().strip()
        if not query:
            return self.all_items()
        results = []
        for ref in self.references.values():
            text_corpus = " ".join([
                ref.citekey,
                ref.title,
                " ".join(ref.authors),
                ref.year,
                ref.journal,
                ref.abstract,
                " ".join(ref.tags)
            ]).lower()
            if query in text_corpus:
                results.append(ref)
        return results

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

    def export_bibtex(self, filepath: str):
        with open(filepath, "w", encoding="utf-8") as f:
            for item in self.references.values():
                f.write(item.to_bibtex() + "\n\n")

    def format_citation(self, citekey: str, style: str = "apa") -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[@{citekey}]"

        first_author = ref.authors[0] if ref.authors else "Anonymous"
        year = ref.year or "n.d."

        if style == "apa":
            if len(ref.authors) > 2:
                return f"({first_author} et al., {year})"
            elif len(ref.authors) == 2:
                return f"({ref.authors[0]} & {ref.authors[1]}, {year})"
            return f"({first_author}, {year})"
        elif style == "ieee":
            return f"[{citekey}]"
        elif style == "chicago":
            return f"({first_author} {year})"
        return f"[@{citekey}]"

    def format_bibliography_entry(self, citekey: str, style: str = "apa") -> str:
        ref = self.get(citekey)
        if not ref:
            return f"[{citekey}] (Reference missing)"

        authors = ", ".join(ref.authors) if ref.authors else "Unknown Author"
        year = f"({ref.year})" if ref.year else "(n.d.)"
        title = ref.title
        journal = ref.journal or ref.booktitle or ref.publisher

        if style == "apa":
            out = f"{authors} {year}. *{title}*."
            if journal:
                out += f" *{journal}*"
                if ref.volume:
                    out += f", {ref.volume}"
                    if ref.number:
                        out += f"({ref.number})"
                if ref.pages:
                    out += f", {ref.pages}"
            if ref.doi:
                out += f". https://doi.org/{ref.doi}"
            return out
        elif style == "ieee":
            out = f"[{citekey}] {authors}, \"{title},\""
            if journal:
                out += f" *{journal}*,"
            if ref.volume:
                out += f" vol. {ref.volume},"
            if ref.pages:
                out += f" pp. {ref.pages},"
            out += f" {ref.year}."
            return out

        # Generic markdown
        return f"- **{authors}** ({ref.year}). *{title}*. {journal}."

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
