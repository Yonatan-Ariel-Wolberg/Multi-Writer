"""
Multi-Writer — Offline CSL 1.0.2 XML Citation Engine & Local Bookmarklet Clipper
======================================================================
Module:       multi_writer.references.csl_engine
Layer:        References
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (xml.etree.ElementTree, json, re, html, datetime, uuid);
              optional defusedxml for hardened XML parsing

Purpose:
    Implements a 100% offline Citation Style Language (CSL 1.0.2) XML parser and
    citation/bibliography formatter (`OfflineCslEngine`) supporting standard `.csl`
    style sheets (`<info>`, `<macro>`, `<citation>`, `<bibliography>`, `<layout>`,
    `<names>`, `<name>`, `<et-al>`, `<label>`, `<substitute>`, `<date>`,
    `<date-part>`, `<text>`, `<number>`, `<group>`, `<choose>`/`<if>`/`<else-if>`/`<else>`,
    `et-al-min`/`et-al-use-first`, `delimiter`, `prefix`/`suffix`, `quotes`,
    `font-style`, `font-weight`, `vertical-align`), shipping built-in offline
    CSL 1.0.2 XML definitions for:
      - APA 7th (`apa`)
      - Nature (`nature`)
      - Vancouver (`vancouver`)
      - IEEE (`ieee`)
      - Chicago Author-Date (`chicago`)
      - Harvard (`harvard`)

    Also provides an offline browser bookmarklet generator
    (`generate_offline_bookmarklet_js`) and local JSON clipper importer
    (`parse_bookmarklet_clipper_json`) converting offline web/article clips into
    Multi-Writer `ReferenceItem`-compatible dictionaries.

Key Invariants & Design Notes:
    - Strict air-gap: zero network imports, zero external URL fetches.
    - Hardened XML parsing: uses `defusedxml.ElementTree` when installed, and
      strictly rejects `<!DOCTYPE` / `<!ENTITY` declarations before parsing with
      stdlib `xml.etree.ElementTree` to prevent XXE / entity-expansion attacks.
    - Authentic CSL `<group>` suppression: if a `<group>` references variables or
      macros and all variable-backed outputs are empty, static `<text value="..."/>`
      labels inside that group are suppressed automatically.
"""

from __future__ import annotations

import datetime
import html
import json
import os
import re
import uuid
import xml.etree.ElementTree as _StdET
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from ..core.logging_utils import get_logger, log_suppressed

try:
    import defusedxml.ElementTree as _SafeET  # type: ignore
except ImportError:
    _SafeET = None

_logger = get_logger("references.csl_engine")

_CSL_NS = "http://purl.org/net/xbiblio/csl"
_DANGEROUS_XML_RE = re.compile(r"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(1[6-9]\d{2}|20\d{2}|21\d{2})\b")
_DOI_PREFIX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.IGNORECASE)

_CSL_TERMS: Dict[str, Dict[str, str]] = {
    "and": {"long": "and", "symbol": "&", "short": "and"},
    "et-al": {"long": "et al.", "short": "et al."},
    "no date": {"long": "n.d.", "short": "n.d."},
    "in": {"long": "in", "short": "in"},
    "page": {"long": "page", "short": "p."},
    "pages": {"long": "pages", "short": "pp."},
    "volume": {"long": "volume", "short": "vol."},
    "issue": {"long": "number", "short": "no."},
    "editor": {"long": "editor", "short": "ed."},
    "editors": {"long": "editors", "short": "eds."},
    "retrieved": {"long": "Retrieved from", "short": "Retrieved from"},
    "available at": {"long": "Available at:", "short": "Available at:"},
}

_ENTRY_TO_CSL_TYPE: Dict[str, str] = {
    "article": "article-journal",
    "article-journal": "article-journal",
    "inproceedings": "paper-conference",
    "conference": "paper-conference",
    "paper-conference": "paper-conference",
    "incollection": "chapter",
    "inbook": "chapter",
    "chapter": "chapter",
    "book": "book",
    "booklet": "book",
    "proceedings": "book",
    "phdthesis": "thesis",
    "mastersthesis": "thesis",
    "thesis": "thesis",
    "techreport": "report",
    "manual": "report",
    "report": "report",
    "unpublished": "manuscript",
    "manuscript": "manuscript",
    "webpage": "webpage",
    "misc": "webpage",
}

# ==============================================================================
# Built-In Offline CSL 1.0.2 XML Definitions (6 Canonical Styles)
# ==============================================================================

_APA_7_CSL_XML = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info>
    <title>American Psychological Association 7th edition</title>
    <id>http://www.zotero.org/styles/apa</id>
    <category citation-format="author-date"/>
    <summary>APA 7th edition author-date style (offline built-in CSL 1.0.2)</summary>
    <updated>2026-01-01T00:00:00+00:00</updated>
  </info>
  <macro name="author-bib">
    <names variable="author">
      <name name-as-sort-order="all" and="symbol" sort-separator=", " initialize-with=". " delimiter=", " delimiter-precedes-last="always"/>
      <substitute>
        <names variable="editor"/>
        <text variable="title"/>
      </substitute>
    </names>
  </macro>
  <macro name="author-short">
    <names variable="author">
      <name form="short" and="symbol" delimiter=", "/>
      <substitute>
        <names variable="editor"/>
        <text variable="title"/>
      </substitute>
    </names>
  </macro>
  <macro name="issued-year">
    <choose>
      <if variable="issued">
        <date variable="issued">
          <date-part name="year"/>
        </date>
      </if>
      <else>
        <text term="no date" form="short"/>
      </else>
    </choose>
  </macro>
  <macro name="container-info">
    <choose>
      <if type="article-journal">
        <group delimiter=", ">
          <text variable="container-title" font-style="italic"/>
          <group>
            <text variable="volume" font-style="italic"/>
            <text variable="issue" prefix="(" suffix=")"/>
          </group>
          <text variable="page"/>
        </group>
      </if>
      <else-if type="chapter paper-conference" match="any">
        <group delimiter=", ">
          <group delimiter=" ">
            <text value="In"/>
            <text variable="container-title" font-style="italic"/>
            <text variable="page" prefix="(pp. " suffix=")"/>
          </group>
          <text variable="publisher"/>
        </group>
      </else-if>
      <else>
        <text variable="publisher"/>
      </else>
    </choose>
  </macro>
  <macro name="access">
    <choose>
      <if variable="DOI">
        <text variable="DOI" prefix="https://doi.org/"/>
      </if>
      <else-if variable="URL">
        <text variable="URL"/>
      </else-if>
    </choose>
  </macro>
  <citation et-al-min="3" et-al-use-first="1" disambiguate-add-year-suffix="true">
    <layout prefix="(" suffix=")" delimiter="; ">
      <group delimiter=", ">
        <text macro="author-short"/>
        <text macro="issued-year"/>
      </group>
    </layout>
  </citation>
  <bibliography et-al-min="21" et-al-use-first="19">
    <layout suffix=".">
      <group delimiter=" ">
        <text macro="author-bib"/>
        <text macro="issued-year" prefix="(" suffix=")."/>
        <choose>
          <if type="book">
            <text variable="title" font-style="italic" suffix="."/>
          </if>
          <else>
            <text variable="title" suffix="."/>
          </else>
        </choose>
        <text macro="container-info" suffix="."/>
        <text macro="access"/>
      </group>
    </layout>
  </bibliography>
</style>
"""

_NATURE_CSL_XML = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info>
    <title>Nature</title>
    <id>http://www.zotero.org/styles/nature</id>
    <category citation-format="numeric"/>
    <summary>Nature numeric style (offline built-in CSL 1.0.2)</summary>
    <updated>2026-01-01T00:00:00+00:00</updated>
  </info>
  <macro name="author">
    <names variable="author">
      <name sort-separator=", " delimiter=", " and="symbol" initialize-with=". " delimiter-precedes-last="never" name-as-sort-order="all"/>
      <et-al font-style="italic"/>
    </names>
  </macro>
  <macro name="issued-year">
    <date variable="issued">
      <date-part name="year"/>
    </date>
  </macro>
  <citation et-al-min="6" et-al-use-first="1">
    <layout vertical-align="sup" delimiter=",">
      <text variable="citation-number"/>
    </layout>
  </citation>
  <bibliography et-al-min="6" et-al-use-first="1">
    <layout suffix=".">
      <text variable="citation-number" suffix=". "/>
      <group delimiter=" ">
        <text macro="author"/>
        <text variable="title" suffix="."/>
        <text variable="container-title" font-style="italic"/>
        <group delimiter=", ">
          <text variable="volume" font-weight="bold"/>
          <text variable="page"/>
        </group>
        <text macro="issued-year" prefix="(" suffix=")"/>
      </group>
    </layout>
  </bibliography>
</style>
"""

_VANCOUVER_CSL_XML = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info>
    <title>Vancouver</title>
    <id>http://www.zotero.org/styles/vancouver</id>
    <category citation-format="numeric"/>
    <summary>Vancouver ICMJE biomedical numeric style (offline built-in CSL 1.0.2)</summary>
    <updated>2026-01-01T00:00:00+00:00</updated>
  </info>
  <macro name="author">
    <names variable="author">
      <name sort-separator=" " initialize-with="" name-as-sort-order="all" delimiter=", " delimiter-precedes-last="always"/>
    </names>
  </macro>
  <macro name="issued-year">
    <date variable="issued">
      <date-part name="year"/>
    </date>
  </macro>
  <citation et-al-min="7" et-al-use-first="6">
    <layout prefix="(" suffix=")" delimiter=",">
      <text variable="citation-number"/>
    </layout>
  </citation>
  <bibliography et-al-min="7" et-al-use-first="6">
    <layout suffix=".">
      <text variable="citation-number" suffix=". "/>
      <group delimiter=". ">
        <text macro="author"/>
        <text variable="title"/>
        <text variable="container-title"/>
        <group>
          <text macro="issued-year"/>
          <text variable="volume" prefix=";"/>
          <text variable="issue" prefix="(" suffix=")"/>
          <text variable="page" prefix=":"/>
        </group>
        <text variable="DOI" prefix="doi:"/>
      </group>
    </layout>
  </bibliography>
</style>
"""

_IEEE_CSL_XML = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info>
    <title>IEEE</title>
    <id>http://www.zotero.org/styles/ieee</id>
    <category citation-format="numeric"/>
    <summary>IEEE engineering numeric bracket style (offline built-in CSL 1.0.2)</summary>
    <updated>2026-01-01T00:00:00+00:00</updated>
  </info>
  <macro name="author">
    <names variable="author">
      <name and="text" delimiter=", " initialize-with=". "/>
      <et-al font-style="italic"/>
    </names>
  </macro>
  <macro name="issued-year">
    <date variable="issued">
      <date-part name="year"/>
    </date>
  </macro>
  <citation et-al-min="7" et-al-use-first="1">
    <layout prefix="[" suffix="]" delimiter="], [">
      <text variable="citation-number"/>
    </layout>
  </citation>
  <bibliography et-al-min="7" et-al-use-first="1">
    <layout suffix=".">
      <text variable="citation-number" prefix="[" suffix="] "/>
      <group delimiter=", ">
        <text macro="author"/>
        <text variable="title" quotes="true"/>
        <text variable="container-title" font-style="italic"/>
        <text variable="volume" prefix="vol. "/>
        <text variable="issue" prefix="no. "/>
        <text variable="page" prefix="pp. "/>
        <text macro="issued-year"/>
      </group>
      <text variable="DOI" prefix=", doi: "/>
    </layout>
  </bibliography>
</style>
"""

_CHICAGO_AD_CSL_XML = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info>
    <title>Chicago Manual of Style 17th edition (author-date)</title>
    <id>http://www.zotero.org/styles/chicago-author-date</id>
    <category citation-format="author-date"/>
    <summary>Chicago 17th Author-Date style (offline built-in CSL 1.0.2)</summary>
    <updated>2026-01-01T00:00:00+00:00</updated>
  </info>
  <macro name="author-bib">
    <names variable="author">
      <name name-as-sort-order="first" and="text" sort-separator=", " delimiter=", " delimiter-precedes-last="always"/>
      <substitute>
        <names variable="editor"/>
        <text variable="title"/>
      </substitute>
    </names>
  </macro>
  <macro name="author-short">
    <names variable="author">
      <name form="short" and="text" delimiter=", "/>
      <substitute>
        <names variable="editor"/>
        <text variable="title"/>
      </substitute>
    </names>
  </macro>
  <macro name="issued-year">
    <choose>
      <if variable="issued">
        <date variable="issued">
          <date-part name="year"/>
        </date>
      </if>
      <else>
        <text term="no date" form="short"/>
      </else>
    </choose>
  </macro>
  <citation et-al-min="4" et-al-use-first="1">
    <layout prefix="(" suffix=")" delimiter="; ">
      <group delimiter=" ">
        <text macro="author-short"/>
        <text macro="issued-year"/>
      </group>
    </layout>
  </citation>
  <bibliography et-al-min="11" et-al-use-first="7">
    <layout suffix=".">
      <group delimiter=". ">
        <text macro="author-bib"/>
        <text macro="issued-year"/>
        <choose>
          <if type="book">
            <text variable="title" font-style="italic"/>
          </if>
          <else>
            <text variable="title" quotes="true"/>
          </else>
        </choose>
        <group delimiter=" ">
          <text variable="container-title" font-style="italic"/>
          <group>
            <text variable="volume"/>
            <text variable="issue" prefix=", no. "/>
            <text variable="page" prefix=": "/>
          </group>
        </group>
        <text variable="DOI" prefix="https://doi.org/"/>
      </group>
    </layout>
  </bibliography>
</style>
"""

_HARVARD_CSL_XML = """<?xml version="1.0" encoding="utf-8"?>
<style xmlns="http://purl.org/net/xbiblio/csl" class="in-text" version="1.0">
  <info>
    <title>Harvard (Cite Them Right)</title>
    <id>http://www.zotero.org/styles/harvard-cite-them-right</id>
    <category citation-format="author-date"/>
    <summary>Harvard author-date style (offline built-in CSL 1.0.2)</summary>
    <updated>2026-01-01T00:00:00+00:00</updated>
  </info>
  <macro name="author-bib">
    <names variable="author">
      <name name-as-sort-order="all" and="text" sort-separator=", " initialize-with="." delimiter=", " delimiter-precedes-last="never"/>
      <substitute>
        <names variable="editor"/>
        <text variable="title"/>
      </substitute>
    </names>
  </macro>
  <macro name="author-short">
    <names variable="author">
      <name form="short" and="text" delimiter=", "/>
      <substitute>
        <names variable="editor"/>
        <text variable="title"/>
      </substitute>
    </names>
  </macro>
  <macro name="issued-year">
    <choose>
      <if variable="issued">
        <date variable="issued">
          <date-part name="year"/>
        </date>
      </if>
      <else>
        <text term="no date" form="short"/>
      </else>
    </choose>
  </macro>
  <citation et-al-min="4" et-al-use-first="1">
    <layout prefix="(" suffix=")" delimiter="; ">
      <group delimiter=", ">
        <text macro="author-short"/>
        <text macro="issued-year"/>
      </group>
    </layout>
  </citation>
  <bibliography et-al-min="4" et-al-use-first="1">
    <layout suffix=".">
      <group delimiter=" ">
        <text macro="author-bib"/>
        <text macro="issued-year" prefix="(" suffix=")"/>
        <group delimiter=", ">
          <text variable="title" prefix="'" suffix="'"/>
          <text variable="container-title" font-style="italic"/>
          <group>
            <text variable="volume"/>
            <text variable="issue" prefix="(" suffix=")"/>
          </group>
          <text variable="page" prefix="pp. "/>
        </group>
        <text variable="DOI" prefix="doi:"/>
      </group>
    </layout>
  </bibliography>
</style>
"""

BUILTIN_CSL_STYLES: Dict[str, str] = {
    "apa": _APA_7_CSL_XML,
    "nature": _NATURE_CSL_XML,
    "vancouver": _VANCOUVER_CSL_XML,
    "ieee": _IEEE_CSL_XML,
    "chicago": _CHICAGO_AD_CSL_XML,
    "harvard": _HARVARD_CSL_XML,
}

_STYLE_ALIASES: Dict[str, str] = {
    "apa": "apa",
    "apa7": "apa",
    "apa 7": "apa",
    "apa 7th": "apa",
    "apa-7": "apa",
    "apa-7th": "apa",
    "nature": "nature",
    "vancouver": "vancouver",
    "icmje": "vancouver",
    "ieee": "ieee",
    "chicago": "chicago",
    "chicago-author-date": "chicago",
    "chicago author-date": "chicago",
    "harvard": "harvard",
    "harvard-cite-them-right": "harvard",
}


# ==============================================================================
# Safe XML & Name/Item Normalization Helpers
# ==============================================================================

def _local_tag(elem: Any) -> str:
    tag = str(getattr(elem, "tag", "") or "")
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _parse_xml_safe(xml_text: str) -> Any:
    """Safely parses CSL 1.0.2 XML while blocking XXE/DOCTYPE entity expansion."""
    raw = str(xml_text or "").lstrip("\ufeff").strip()
    if not raw:
        raise ValueError("CSL XML content is empty.")
    if _DANGEROUS_XML_RE.search(raw):
        raise ValueError("Blocked unsafe XML DTD/ENTITY declaration in CSL style.")
    if _SafeET is not None:
        return _SafeET.fromstring(raw.encode("utf-8"))
    return _StdET.fromstring(raw)


def _parse_person_name(raw_name: Any) -> Dict[str, str]:
    """Converts a string ('Wolberg, Yonatan', '{World Health Organization}', or CSL dict) into {family, given, literal}."""
    if isinstance(raw_name, dict):
        if raw_name.get("literal"):
            return {"literal": str(raw_name["literal"]).strip(), "family": "", "given": ""}
        return {
            "family": str(raw_name.get("family", "") or "").strip(),
            "given": str(raw_name.get("given", "") or "").strip(),
            "literal": "",
        }
    s = str(raw_name or "").strip()
    if not s:
        return {"family": "", "given": "", "literal": ""}
    # Respect BibTeX brace-protected institutional/corporate authors like "{World Health Organization}"
    if len(s) >= 2 and s[0] == "{" and s[-1] == "}":
        return {"literal": s[1:-1].strip(), "family": "", "given": ""}
    if "," in s:
        fam, giv = s.split(",", 1)
        return {"family": fam.strip(), "given": giv.strip(), "literal": ""}
    parts = s.split()
    if len(parts) == 1:
        return {"family": parts[0], "given": "", "literal": ""}
    return {"family": parts[-1], "given": " ".join(parts[:-1]), "literal": ""}


def _initialize_given(given: str, init_with: str) -> str:
    """Initializes given names according to CSL `initialize-with` (e.g. '. ', '.', '')."""
    tokens = [t for t in re.split(r"[\s\-]+", (given or "").strip()) if t]
    if not tokens:
        return ""
    initials = []
    for tok in tokens:
        clean = tok.rstrip(".")
        if clean:
            initials.append(clean[0].upper() + init_with)
    joined = "".join(initials)
    # Strip trailing whitespace when initialize-with ends in space (e.g. '. ')
    return joined.rstrip()


def _normalize_csl_item(item: Any, citation_number: int = 1) -> Dict[str, Any]:
    """Normalizes a ReferenceItem object, internal dict, or CSL-JSON dict into CSL 1.0.2 fields."""
    if hasattr(item, "to_dict") and callable(item.to_dict):
        d = dict(item.to_dict())
    elif isinstance(item, dict):
        d = dict(item)
    else:
        raise TypeError(f"Unsupported citation item type: {type(item).__name__}")

    # Entry type normalization
    raw_type = str(d.get("type") or d.get("entry_type") or "article").strip().lower()
    csl_type = _ENTRY_TO_CSL_TYPE.get(raw_type, raw_type or "article-journal")

    # Authors & Editors
    raw_authors = d.get("author") if d.get("author") is not None else d.get("authors", [])
    if isinstance(raw_authors, str):
        raw_authors = [a.strip() for a in re.split(r"\s+and\s+|;", raw_authors) if a.strip()]
    authors = [_parse_person_name(a) for a in (raw_authors or [])]
    authors = [a for a in authors if a["family"] or a["given"] or a["literal"]]

    raw_editors = d.get("editor") if d.get("editor") is not None else d.get("editors", [])
    if isinstance(raw_editors, str):
        raw_editors = [e.strip() for e in re.split(r"\s+and\s+|;", raw_editors) if e.strip()]
    editors = [_parse_person_name(e) for e in (raw_editors or [])]
    editors = [e for e in editors if e["family"] or e["given"] or e["literal"]]

    # Issued date parts (guard bool and non-ASCII unicode digits like '²')
    date_parts: List[int] = []
    issued = d.get("issued")
    if isinstance(issued, dict) and isinstance(issued.get("date-parts"), list) and issued["date-parts"]:
        first_dp = issued["date-parts"][0]
        if isinstance(first_dp, list):
            for part in first_dp:
                if isinstance(part, int) and not isinstance(part, bool):
                    date_parts.append(part)
                else:
                    ps = str(part or "").strip()
                    if ps.isascii() and ps.isdigit():
                        date_parts.append(int(ps))
    if not date_parts:
        raw_year_v = d.get("year")
        if not isinstance(raw_year_v, bool):
            raw_year = str(raw_year_v or "").strip()
            m_y = re.search(r"\b([12]\d{3})\b", raw_year)
            if m_y:
                date_parts = [int(m_y.group(1))]

    # DOI normalization (strip redundant URL prefix so CSL prefix="https://doi.org/" never doubles)
    raw_doi = str(d.get("DOI") or d.get("doi") or "").strip()
    clean_doi = _DOI_PREFIX_RE.sub("", raw_doi).strip()

    container_title = str(
        d.get("container-title") or d.get("journal") or d.get("booktitle") or ""
    ).strip()

    return {
        "id": str(d.get("id") or d.get("citekey") or f"item{citation_number}"),
        "type": csl_type,
        "title": str(d.get("title") or "").strip(),
        "author": authors,
        "editor": editors,
        "issued": date_parts,
        "container-title": container_title,
        "publisher": str(d.get("publisher") or "").strip(),
        "volume": str(d.get("volume") or "").strip(),
        "issue": str(d.get("issue") or d.get("number") or "").strip(),
        "page": str(d.get("page") or d.get("pages") or "").strip(),
        "DOI": clean_doi,
        "URL": str(d.get("URL") or d.get("url") or "").strip(),
        "abstract": str(d.get("abstract") or "").strip(),
        "citation-number": str(d.get("citation-number") or citation_number),
    }


# ==============================================================================
# Offline CSL 1.0.2 XML Citation Engine
# ==============================================================================

class OfflineCslEngine:
    """
    100% offline CSL 1.0.2 XML citation & bibliography engine supporting custom
    `.csl` XML files plus built-in APA 7th, Nature, Vancouver, IEEE, Chicago
    Author-Date, and Harvard definitions.
    """

    def __init__(
        self,
        style: str = "apa",
        *,
        csl_xml: Optional[str] = None,
        csl_path: Optional[str] = None,
    ) -> None:
        self.root: Any = None
        self.style_name: str = ""
        self.info: Dict[str, str] = {}
        self.macros: Dict[str, Any] = {}
        self.citation_elem: Any = None
        self.bibliography_elem: Any = None

        if csl_path is not None:
            self.load_csl_file(csl_path)
        elif csl_xml is not None:
            self.load_csl_xml(csl_xml, style_name=style)
        else:
            self.load_style(style)

    @staticmethod
    def list_builtin_styles() -> List[str]:
        """Returns canonical IDs of all 6 built-in offline CSL 1.0.2 styles."""
        return list(BUILTIN_CSL_STYLES.keys())

    def load_style(self, style_name: str) -> Dict[str, str]:
        """Loads one of the built-in offline CSL 1.0.2 styles (apa/nature/vancouver/ieee/chicago/harvard)."""
        norm = _STYLE_ALIASES.get(str(style_name or "apa").strip().lower())
        if norm is None or norm not in BUILTIN_CSL_STYLES:
            raise ValueError(
                f"Unknown built-in CSL style {style_name!r}. Available: {', '.join(BUILTIN_CSL_STYLES.keys())}"
            )
        return self.load_csl_xml(BUILTIN_CSL_STYLES[norm], style_name=norm)

    def load_csl_file(self, csl_path: str) -> Dict[str, str]:
        """Loads and parses a standard `.csl` 1.0.2 XML file strictly offline."""
        if not csl_path or not os.path.isfile(csl_path):
            raise FileNotFoundError(f"CSL style file not found: {csl_path!r}")
        if os.path.getsize(csl_path) > 5 * 1024 * 1024:
            raise ValueError(f"CSL style file exceeds 5 MiB size limit: {csl_path!r}")
        with open(csl_path, "r", encoding="utf-8") as fh:
            xml_text = fh.read()
        stem = os.path.splitext(os.path.basename(csl_path))[0]
        return self.load_csl_xml(xml_text, style_name=stem)

    def load_csl_xml(self, xml_text: str, style_name: str = "custom") -> Dict[str, str]:
        """Parses a CSL 1.0.2 XML string into internal `<info>`, `<macro>`, `<citation>`, `<bibliography>` AST."""
        root = _parse_xml_safe(xml_text)
        if _local_tag(root) != "style":
            raise ValueError(f"Invalid CSL root element <{_local_tag(root)}>; expected <style>.")

        self.root = root
        self.style_name = str(style_name or "custom").strip()
        self.info = {
            "style_key": self.style_name,
            "title": self.style_name,
            "id": "",
            "citation_format": "author-date",
            "summary": "",
            "updated": "",
            "class": str(root.attrib.get("class", "in-text")),
            "version": str(root.attrib.get("version", "1.0")),
        }
        self.macros = {}
        self.citation_elem = None
        self.bibliography_elem = None

        for child in list(root):
            tag = _local_tag(child)
            if tag == "info":
                for info_child in list(child):
                    itag = _local_tag(info_child)
                    if itag in ("title", "id", "summary", "updated") and info_child.text:
                        self.info[itag] = info_child.text.strip()
                    elif itag == "category" and info_child.attrib.get("citation-format"):
                        self.info["citation_format"] = info_child.attrib["citation-format"].strip()
            elif tag == "macro":
                m_name = str(child.attrib.get("name", "")).strip()
                if m_name:
                    self.macros[m_name] = child
            elif tag == "citation":
                self.citation_elem = child
            elif tag == "bibliography":
                self.bibliography_elem = child

        return dict(self.info)

    def get_style_info(self) -> Dict[str, str]:
        """Returns parsed `<info>` metadata for the currently loaded CSL 1.0.2 style."""
        return dict(self.info)

    _MAX_CSL_DEPTH = 64

    @staticmethod
    def _escape_latex_leaf(text: str) -> str:
        lmap = {
            "\\": r"\textbackslash{}",
            "&": r"\&",
            "%": r"\%",
            "$": r"\$",
            "#": r"\#",
            "_": r"\_",
            "{": r"\{",
            "}": r"\}",
            "~": r"\textasciitilde{}",
            "^": r"\textasciicircum{}",
        }
        return re.sub(r"[\\&%$#_{}~^]", lambda m: lmap[m.group(0)], text)

    @staticmethod
    def _apply_formatting(
        text: str,
        attrib: Dict[str, str],
        output_format: str = "plain",
        *,
        already_escaped: bool = False,
    ) -> str:
        """
        Applies CSL formatting attributes (quotes, text-case, font-style, font-weight,
        vertical-align, prefix/suffix). Escapes HTML/LaTeX strictly once on raw leaf
        text (never double/triple-escaping rendered child markup).
        """
        if not text:
            return ""
        out = text
        tcase = attrib.get("text-case", "").strip().lower()
        if not already_escaped:
            if tcase == "uppercase":
                out = out.upper()
            elif tcase == "lowercase":
                out = out.lower()
            elif tcase == "title":
                out = out.title()
            elif tcase == "capitalize-first" and out:
                out = out[0].upper() + out[1:]

        if attrib.get("quotes", "").lower() == "true":
            out = f'"{out}"'

        fmt = (output_format or "plain").strip().lower()
        if not already_escaped:
            if fmt == "html":
                out = html.escape(out)
            elif fmt == "latex":
                out = OfflineCslEngine._escape_latex_leaf(out)

        font_style = attrib.get("font-style", "").strip().lower()
        font_weight = attrib.get("font-weight", "").strip().lower()
        vert_align = attrib.get("vertical-align", "").strip().lower()

        if font_style == "italic":
            if fmt == "html":
                out = f"<em>{out}</em>"
            elif fmt == "markdown":
                out = f"*{out}*"
            elif fmt == "latex":
                out = f"\\textit{{{out}}}"
        if font_weight == "bold":
            if fmt == "html":
                out = f"<strong>{out}</strong>"
            elif fmt == "markdown":
                out = f"**{out}**"
            elif fmt == "latex":
                out = f"\\textbf{{{out}}}"
        if vert_align == "sup":
            if fmt == "html":
                out = f"<sup>{out}</sup>"
            elif fmt == "markdown":
                out = f"^{out}^"
            elif fmt == "latex":
                out = f"\\textsuperscript{{{out}}}"

        prefix = attrib.get("prefix", "")
        suffix = attrib.get("suffix", "")
        if fmt == "html":
            prefix = html.escape(prefix)
            suffix = html.escape(suffix)
        elif fmt == "latex":
            prefix = OfflineCslEngine._escape_latex_leaf(prefix)
            suffix = OfflineCslEngine._escape_latex_leaf(suffix)
        # Avoid doubling identical trailing punctuation (e.g. "Title.." when title already ends with ".")
        if suffix and out.endswith(suffix) and suffix in (".", ",", ";", ":"):
            suffix = ""
        return f"{prefix}{out}{suffix}"

    def _format_names_node(
        self,
        elem: Any,
        item: Dict[str, Any],
        ctx: Dict[str, Any],
    ) -> Tuple[str, bool]:
        """Renders a CSL `<names>` element with `<name>`, `<et-al>`, `<label>`, and `<substitute>`."""
        variables = [v.strip() for v in str(elem.attrib.get("variable", "author")).split() if v.strip()]
        name_elem = None
        et_al_elem = None
        label_elem = None
        sub_elem = None
        for ch in list(elem):
            ctag = _local_tag(ch)
            if ctag == "name":
                name_elem = ch
            elif ctag == "et-al":
                et_al_elem = ch
            elif ctag == "label":
                label_elem = ch
            elif ctag == "substitute":
                sub_elem = ch

        people: List[Dict[str, str]] = []
        used_var = ""
        for v in variables:
            cand = item.get(v)
            if isinstance(cand, list) and cand:
                people = cand
                used_var = v
                break

        if not people:
            if sub_elem is not None:
                for sub_ch in list(sub_elem):
                    sub_txt, sub_has_var = self._render_node(sub_ch, item, ctx)
                    if sub_txt:
                        return self._apply_formatting(
                            sub_txt, elem.attrib, ctx["output_format"], already_escaped=True
                        ), sub_has_var
            return "", False

        n_attr = name_elem.attrib if name_elem is not None else {}
        form = n_attr.get("form", "long").strip().lower()
        and_mode = n_attr.get("and", "").strip().lower()
        delim = n_attr.get("delimiter", ", ")
        init_with = n_attr.get("initialize-with")
        sort_order = n_attr.get("name-as-sort-order", "").strip().lower()
        sort_sep = n_attr.get("sort-separator", ", ")
        delim_pre_last = n_attr.get("delimiter-precedes-last", "contextual").strip().lower()

        # Inherit et-al-min / et-al-use-first from <name> or enclosing <citation>/<bibliography>
        et_al_min_raw = n_attr.get("et-al-min") or ctx.get("et_al_min")
        et_al_use_raw = n_attr.get("et-al-use-first") or ctx.get("et_al_use_first")
        et_al_min = (
            int(str(et_al_min_raw))
            if (et_al_min_raw and str(et_al_min_raw).isascii() and str(et_al_min_raw).isdigit())
            else 0
        )
        et_al_use_first = (
            int(str(et_al_use_raw))
            if (et_al_use_raw and str(et_al_use_raw).isascii() and str(et_al_use_raw).isdigit())
            else 1
        )

        use_et_al = bool(et_al_min > 0 and len(people) >= et_al_min)
        selected = people[: max(1, et_al_use_first)] if use_et_al else people

        out_fmt = (ctx["output_format"] or "plain").strip().lower()
        def _esc_piece(s: str) -> str:
            if out_fmt == "html":
                return html.escape(s)
            if out_fmt == "latex":
                return self._escape_latex_leaf(s)
            return s

        formatted_people: List[str] = []
        for idx, person in enumerate(selected):
            if person.get("literal"):
                formatted_people.append(_esc_piece(person["literal"]))
                continue
            fam = person.get("family", "")
            giv = person.get("given", "")
            if not fam and giv:
                formatted_people.append(_esc_piece(giv))
                continue
            if form == "short" or not giv:
                formatted_people.append(_esc_piece(fam))
                continue
            giv_disp = _initialize_given(giv, init_with) if init_with is not None else giv
            if sort_order == "all" or (sort_order == "first" and idx == 0):
                formatted_people.append(_esc_piece(f"{fam}{sort_sep}{giv_disp}".strip()))
            else:
                formatted_people.append(_esc_piece(f"{giv_disp} {fam}".strip()))

        delim_esc = _esc_piece(delim)
        if use_et_al:
            et_al_str = _CSL_TERMS["et-al"]["long"]
            if et_al_elem is not None:
                et_al_str = self._apply_formatting(et_al_str, et_al_elem.attrib, out_fmt)
            else:
                et_al_str = _esc_piece(et_al_str)
            if len(formatted_people) == 1:
                joined = f"{formatted_people[0]} {et_al_str}"
            else:
                joined = f"{delim_esc.join(formatted_people)}{delim_esc}{et_al_str}"
        elif len(formatted_people) == 1:
            joined = formatted_people[0]
        elif and_mode in ("text", "symbol"):
            conj = _esc_piece("&" if and_mode == "symbol" else "and")
            if len(formatted_people) == 2:
                sep = f"{delim_esc}{conj} " if delim_pre_last == "always" else f" {conj} "
                joined = f"{formatted_people[0]}{sep}{formatted_people[1]}"
            else:
                head = delim_esc.join(formatted_people[:-1])
                sep = f" {conj} " if delim_pre_last == "never" else f"{delim_esc}{conj} "
                joined = f"{head}{sep}{formatted_people[-1]}"
        else:
            joined = delim_esc.join(formatted_people)

        if label_elem is not None and used_var == "editor":
            lbl_form = label_elem.attrib.get("form", "short").strip().lower()
            term_key = "editors" if len(people) > 1 else "editor"
            lbl_txt = _CSL_TERMS.get(term_key, {}).get(lbl_form, "ed.")
            joined += self._apply_formatting(lbl_txt, label_elem.attrib, out_fmt)

        return self._apply_formatting(joined, elem.attrib, out_fmt, already_escaped=True), True

    def _format_date_node(self, elem: Any, item: Dict[str, Any], ctx: Dict[str, Any]) -> Tuple[str, bool]:
        var_name = str(elem.attrib.get("variable", "issued")).strip()
        parts = item.get(var_name)
        if not isinstance(parts, list) or not parts:
            return "", False

        year = str(parts[0]) if len(parts) >= 1 else ""
        year_suffix = str(item.get("year-suffix", "") or "") if var_name == "issued" else ""
        if year and year_suffix:
            year = f"{year}{year_suffix}"
        month = str(parts[1]) if len(parts) >= 2 else ""
        day = str(parts[2]) if len(parts) >= 3 else ""
        part_map = {"year": year, "month": month, "day": day}

        out_fmt = (ctx["output_format"] or "plain").strip().lower()
        delim = elem.attrib.get("delimiter", "-")
        delim_esc = html.escape(delim) if out_fmt == "html" else delim
        rendered_parts: List[str] = []
        date_part_elems = [c for c in list(elem) if _local_tag(c) == "date-part"]
        if not date_part_elems:
            if year:
                rendered_parts.append(self._apply_formatting(year, {}, out_fmt))
        else:
            for dp in date_part_elems:
                pname = dp.attrib.get("name", "year").strip().lower()
                val = part_map.get(pname, "")
                if val:
                    rendered_parts.append(self._apply_formatting(val, dp.attrib, out_fmt))

        if not rendered_parts:
            return "", False
        joined = delim_esc.join(rendered_parts)
        return self._apply_formatting(joined, elem.attrib, out_fmt, already_escaped=True), True

    def _eval_condition(self, cond_elem: Any, item: Dict[str, Any]) -> bool:
        """Evaluates CSL `<if>` / `<else-if>` attributes (`type`, `variable`, `is-numeric`, `match`)."""
        match_mode = str(cond_elem.attrib.get("match", "all")).strip().lower()
        checks: List[bool] = []

        if "type" in cond_elem.attrib:
            types = [t.strip().lower() for t in cond_elem.attrib["type"].split() if t.strip()]
            item_type = str(item.get("type", "")).lower()
            for t in types:
                checks.append(item_type == t)

        if "variable" in cond_elem.attrib:
            vars_list = [v.strip() for v in cond_elem.attrib["variable"].split() if v.strip()]
            for v in vars_list:
                val = item.get(v)
                checks.append(bool(val))

        if "is-numeric" in cond_elem.attrib:
            vars_list = [v.strip() for v in cond_elem.attrib["is-numeric"].split() if v.strip()]
            for v in vars_list:
                val = str(item.get(v, "") or "").strip()
                checks.append(bool(re.search(r"\d", val)))

        if not checks:
            # Never evaluate unsupported/unimplemented CSL condition attributes (e.g. position="ibid") as True!
            return False
        if match_mode == "any":
            return any(checks)
        if match_mode == "none":
            return not any(checks)
        return all(checks)

    def _render_children(
        self,
        parent: Any,
        item: Dict[str, Any],
        ctx: Dict[str, Any],
        delimiter: str = "",
    ) -> Tuple[str, bool, bool]:
        """Renders child nodes, returning (joined_text, saw_variable_call, had_nonempty_variable)."""
        depth = int(ctx.get("depth", 0))
        if depth >= self._MAX_CSL_DEPTH:
            return "", False, False
        pieces: List[str] = []
        saw_var_call = False
        had_nonempty_var = False
        for ch in list(parent):
            ctag = _local_tag(ch)
            if ctag in ("names", "date", "number"):
                saw_var_call = True
            elif ctag == "text" and ("variable" in ch.attrib or "macro" in ch.attrib):
                saw_var_call = True
            elif ctag in ("group", "choose"):
                saw_var_call = True
            txt, var_nonempty = self._render_node(ch, item, ctx)
            if var_nonempty:
                had_nonempty_var = True
            if txt:
                pieces.append(txt)
        out_fmt = (ctx["output_format"] or "plain").strip().lower()
        delim_esc = (
            html.escape(delimiter)
            if out_fmt == "html"
            else (self._escape_latex_leaf(delimiter) if out_fmt == "latex" else delimiter)
        )
        return delim_esc.join(pieces), saw_var_call, had_nonempty_var

    def _render_node(
        self,
        elem: Any,
        item: Dict[str, Any],
        ctx: Dict[str, Any],
    ) -> Tuple[str, bool]:
        """Renders any CSL 1.0.2 rendering node, returning (rendered_text, produced_from_variable)."""
        depth = int(ctx.get("depth", 0)) + 1
        if depth > self._MAX_CSL_DEPTH:
            return "", False
        ctx["depth"] = depth
        try:
            tag = _local_tag(elem)

            if tag == "text":
                if "macro" in elem.attrib:
                    m_name = elem.attrib["macro"].strip()
                    macro_elem = self.macros.get(m_name)
                    if macro_elem is None or m_name in ctx["macro_stack"]:
                        return "", False
                    ctx["macro_stack"].add(m_name)
                    try:
                        inner, _saw, var_ok = self._render_children(macro_elem, item, ctx, delimiter="")
                    finally:
                        ctx["macro_stack"].discard(m_name)
                    if not inner:
                        return "", False
                    return self._apply_formatting(
                        inner, elem.attrib, ctx["output_format"], already_escaped=True
                    ), var_ok

                if "variable" in elem.attrib:
                    v_name = elem.attrib["variable"].strip()
                    raw_val = item.get(v_name)
                    if raw_val is None or raw_val == "" or raw_val == []:
                        return "", False
                    return self._apply_formatting(str(raw_val), elem.attrib, ctx["output_format"]), True

                if "term" in elem.attrib:
                    term_key = elem.attrib["term"].strip().lower()
                    form = elem.attrib.get("form", "long").strip().lower()
                    term_val = _CSL_TERMS.get(term_key, {}).get(form, term_key)
                    return self._apply_formatting(term_val, elem.attrib, ctx["output_format"]), False

                if "value" in elem.attrib:
                    val = str(elem.attrib["value"])
                    return self._apply_formatting(val, elem.attrib, ctx["output_format"]), False
                return "", False

            if tag == "number":
                v_name = elem.attrib.get("variable", "").strip()
                raw_val = str(item.get(v_name, "") or "").strip()
                if not raw_val:
                    return "", False
                return self._apply_formatting(raw_val, elem.attrib, ctx["output_format"]), True

            if tag == "names":
                return self._format_names_node(elem, item, ctx)

            if tag == "date":
                return self._format_date_node(elem, item, ctx)

            if tag == "group":
                delim = elem.attrib.get("delimiter", "")
                joined, saw_var, had_var = self._render_children(elem, item, ctx, delimiter=delim)
                # Authentic CSL 1.0.2 group suppression: drop static text if every variable/macro child was empty
                if saw_var and not had_var:
                    return "", False
                if not joined:
                    return "", False
                return self._apply_formatting(
                    joined, elem.attrib, ctx["output_format"], already_escaped=True
                ), had_var

            if tag == "choose":
                for branch in list(elem):
                    btag = _local_tag(branch)
                    if btag in ("if", "else-if"):
                        if self._eval_condition(branch, item):
                            joined, _saw, had_var = self._render_children(branch, item, ctx, delimiter="")
                            return joined, had_var
                    elif btag == "else":
                        joined, _saw, had_var = self._render_children(branch, item, ctx, delimiter="")
                        return joined, had_var
                return "", False

            return "", False
        finally:
            ctx["depth"] = max(0, int(ctx.get("depth", 1)) - 1)

    @staticmethod
    def _year_suffix_letters(index_zero: int) -> str:
        """Converts 0 -> 'a', 1 -> 'b', ..., 25 -> 'z', 26 -> 'aa'."""
        chars: List[str] = []
        n = index_zero + 1
        while n > 0:
            n, rem = divmod(n - 1, 26)
            chars.append(chr(ord("a") + rem))
        return "".join(reversed(chars))

    def _assign_year_suffixes(self, norm_items: List[Dict[str, Any]]) -> None:
        """
        Implements CSL 1.0.2 ``disambiguate-add-year-suffix="true"``: assigns
        deterministic ``a``, ``b``, ``c`` year suffixes when distinct items share
        the same primary author(s) and publication year.
        """
        if self.citation_elem is None:
            return
        if str(self.citation_elem.attrib.get("disambiguate-add-year-suffix", "")).strip().lower() != "true":
            return

        groups: Dict[Tuple[Tuple[str, ...], str], List[Dict[str, Any]]] = {}
        for item in norm_items:
            issued = item.get("issued")
            year_s = str(issued[0]) if isinstance(issued, list) and issued else ""
            if not year_s:
                continue
            people = item.get("author") or item.get("editor") or []
            if not people:
                continue
            names_key = tuple(
                (p.get("literal") or p.get("family") or p.get("given") or "").strip().lower()
                for p in people
            )
            if not any(names_key):
                continue
            groups.setdefault((names_key, year_s), []).append(item)

        for bucket in groups.values():
            # Assign suffixes per distinct work (distinguished by id/title)
            seen_work_ids: Dict[str, str] = {}
            distinct_works: List[str] = []
            for it in bucket:
                wid = str(it.get("id") or it.get("title") or id(it))
                if wid not in seen_work_ids:
                    seen_work_ids[wid] = ""
                    distinct_works.append(wid)
            if len(distinct_works) < 2:
                continue
            for idx, wid in enumerate(distinct_works):
                seen_work_ids[wid] = self._year_suffix_letters(idx)
            for it in bucket:
                wid = str(it.get("id") or it.get("title") or id(it))
                it["year-suffix"] = seen_work_ids[wid]

    @staticmethod
    def _clean_spacing(text: str) -> str:
        """Tidies double spaces or stray double periods produced when optional CSL fields are blank."""
        cleaned = re.sub(r"[ \t]{2,}", " ", text).strip()
        cleaned = re.sub(r"\.\.(?!\.)", ".", cleaned)
        cleaned = re.sub(r"\s+([.,;:])", r"\1", cleaned)
        return cleaned

    def format_citation(
        self,
        items: Union[Any, Sequence[Any]],
        *,
        citation_numbers: Optional[Sequence[int]] = None,
        locator: str = "",
        output_format: str = "plain",
    ) -> str:
        """Formats an in-text citation for one or more items using the loaded CSL `<citation>` layout."""
        if not isinstance(items, (list, tuple)):
            item_list = [items]
        else:
            item_list = list(items)
        if not item_list:
            return ""

        cit_elem = self.citation_elem
        layout = None
        if cit_elem is not None:
            for ch in list(cit_elem):
                if _local_tag(ch) == "layout":
                    layout = ch
                    break

        if cit_elem is None or layout is None:
            norm = _normalize_csl_item(item_list[0], 1)
            return f"({norm['id']})"

        et_al_min = cit_elem.attrib.get("et-al-min")
        et_al_use_first = cit_elem.attrib.get("et-al-use-first")
        item_delim = layout.attrib.get("delimiter", "; ")
        out_fmt = (output_format or "plain").strip().lower()
        item_delim_esc = html.escape(item_delim) if out_fmt == "html" else item_delim

        norm_items = [
            _normalize_csl_item(
                raw_item,
                citation_number=(
                    int(citation_numbers[idx])
                    if (citation_numbers and idx < len(citation_numbers))
                    else (idx + 1)
                ),
            )
            for idx, raw_item in enumerate(item_list)
        ]
        self._assign_year_suffixes(norm_items)

        rendered_items: List[str] = []
        for idx, norm_item in enumerate(norm_items):
            ctx = {
                "et_al_min": et_al_min,
                "et_al_use_first": et_al_use_first,
                "output_format": output_format,
                "macro_stack": set(),
                "depth": 0,
            }
            part, _saw, _had = self._render_children(layout, norm_item, ctx, delimiter="")
            part = self._clean_spacing(part)
            if locator and idx == len(norm_items) - 1:
                loc_s = html.escape(locator.strip()) if out_fmt == "html" else locator.strip()
                part = f"{part}, {loc_s}" if part else loc_s
            if part:
                rendered_items.append(part)

        joined = item_delim_esc.join(rendered_items)
        return self._apply_formatting(joined, layout.attrib, output_format, already_escaped=True)

    def _format_normalized_bibliography_entry(
        self,
        norm_item: Dict[str, Any],
        *,
        output_format: str = "plain",
    ) -> str:
        bib_elem = self.bibliography_elem
        layout = None
        if bib_elem is not None:
            for ch in list(bib_elem):
                if _local_tag(ch) == "layout":
                    layout = ch
                    break

        if bib_elem is None or layout is None:
            title = norm_item["title"]
            return f"{html.escape(title)}." if (output_format or "").lower() == "html" else f"{title}."

        ctx = {
            "et_al_min": bib_elem.attrib.get("et-al-min"),
            "et_al_use_first": bib_elem.attrib.get("et-al-use-first"),
            "output_format": output_format,
            "macro_stack": set(),
            "depth": 0,
        }
        body, _saw, _had = self._render_children(layout, norm_item, ctx, delimiter="")
        formatted = self._apply_formatting(
            self._clean_spacing(body), layout.attrib, output_format, already_escaped=True
        )
        return self._clean_spacing(formatted)

    def format_bibliography_entry(
        self,
        item: Any,
        *,
        index: int = 1,
        output_format: str = "plain",
    ) -> str:
        """Formats a single bibliography entry using the loaded CSL `<bibliography>` layout."""
        norm_item = _normalize_csl_item(item, citation_number=index)
        return self._format_normalized_bibliography_entry(norm_item, output_format=output_format)

    def format_bibliography(
        self,
        items: Sequence[Any],
        *,
        output_format: str = "plain",
    ) -> List[str]:
        """Formats a list of references into bibliography strings using the loaded CSL 1.0.2 style."""
        norm_items = [
            _normalize_csl_item(it, citation_number=idx)
            for idx, it in enumerate(items or [], start=1)
        ]
        self._assign_year_suffixes(norm_items)
        return [
            self._format_normalized_bibliography_entry(nit, output_format=output_format)
            for nit in norm_items
        ]

    def render_bibliography_text(
        self,
        items: Sequence[Any],
        *,
        output_format: str = "plain",
    ) -> str:
        """Joins formatted bibliography entries cleanly into newline-separated text."""
        return "\n".join(self.format_bibliography(items, output_format=output_format))


# ==============================================================================
# Local Offline Browser Bookmarklet Clipper & JSON Importer
# ==============================================================================

def _slug_citekey(authors: List[str], year: str, title: str) -> str:
    surname = "ref"
    if authors:
        first = _parse_person_name(authors[0])
        raw_s = first.get("family") or first.get("literal") or "ref"
        cleaned = re.sub(r"[^A-Za-z0-9]+", "", raw_s).lower()
        if cleaned:
            surname = cleaned[:16]
    yr = year if re.fullmatch(r"\d{4}", year or "") else "nd"
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9]{3,}", title or "")]
    stop = {"the", "and", "for", "with", "from", "that", "this", "into", "using"}
    kw = next((w for w in words if w not in stop), "")
    return f"{surname}{yr}{kw[:12]}"


def _normalize_single_clip(clip: Dict[str, Any]) -> Dict[str, Any]:
    """Normalizes one offline browser clipper JSON object into a Multi-Writer ReferenceItem dict."""
    if not isinstance(clip, dict):
        raise ValueError("Clipper payload item must be a JSON object.")

    title = str(clip.get("title") or clip.get("citation_title") or "Untitled Web Clip").strip()

    raw_authors = clip.get("authors") if clip.get("authors") is not None else clip.get("author", [])
    authors: List[str] = []
    if isinstance(raw_authors, str):
        for piece in re.split(r";|\s+and\s+", raw_authors):
            p = piece.strip()
            if p:
                authors.append(p)
    elif isinstance(raw_authors, list):
        for entry in raw_authors:
            if isinstance(entry, dict):
                fam = str(entry.get("family", "")).strip()
                giv = str(entry.get("given", "")).strip()
                lit = str(entry.get("literal", "")).strip()
                if lit:
                    authors.append(lit)
                elif fam and giv:
                    authors.append(f"{fam}, {giv}")
                elif fam:
                    authors.append(fam)
            elif str(entry or "").strip():
                authors.append(str(entry).strip())

    raw_year = str(clip.get("year") or clip.get("date") or clip.get("published") or "").strip()
    m_yr = _YEAR_RE.search(raw_year)
    year = m_yr.group(1) if m_yr else raw_year[:4] if raw_year[:4].isdigit() else ""

    raw_doi = str(clip.get("doi") or clip.get("DOI") or "").strip()
    doi = _DOI_PREFIX_RE.sub("", raw_doi).strip()
    url = str(clip.get("url") or clip.get("URL") or "").strip()
    journal = str(clip.get("journal") or clip.get("container-title") or clip.get("publication") or "").strip()
    booktitle = str(clip.get("booktitle") or "").strip()
    publisher = str(clip.get("publisher") or "").strip()
    volume = str(clip.get("volume") or "").strip()
    number = str(clip.get("number") or clip.get("issue") or "").strip()
    pages = str(clip.get("pages") or clip.get("page") or "").strip()
    abstract = str(clip.get("abstract") or "").strip()
    quote = str(clip.get("quote") or clip.get("selection") or "").strip()
    notes = str(clip.get("notes") or "").strip()

    raw_tags = clip.get("tags") or clip.get("keywords") or []
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
    elif isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        tags = []

    citekey = str(clip.get("citekey") or clip.get("id") or "").strip()
    if not citekey:
        citekey = _slug_citekey(authors, year, title)
    citekey = re.sub(r"[^A-Za-z0-9_\-:.]+", "", citekey) or "clipref"

    entry_type = str(clip.get("entry_type") or ("article" if journal or doi else "misc")).strip().lower()
    highlights: List[Dict[str, Any]] = []
    if quote:
        now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        highlights.append({
            "id": f"hl_{uuid.uuid4().hex[:10]}",
            "citekey": citekey,
            "page": max(1, int(clip.get("page") or 1)) if str(clip.get("page") or "").isdigit() else 1,
            "quote": quote,
            "note": notes,
            "color": "yellow",
            "created_at": now_iso,
        })
        if quote not in notes:
            notes = f'{notes}\nQuote: "{quote}"'.strip() if notes else f'Quote: "{quote}"'

    return {
        "citekey": citekey,
        "entry_type": entry_type,
        "title": title,
        "authors": authors,
        "editors": [],
        "year": year,
        "journal": journal,
        "booktitle": booktitle,
        "publisher": publisher,
        "volume": volume,
        "number": number,
        "pages": pages,
        "doi": doi,
        "url": url,
        "abstract": abstract,
        "tags": list(dict.fromkeys(tags)),
        "collections": [],
        "pdf_path": "",
        "notes": notes,
        "highlights": highlights,
    }


def parse_bookmarklet_clipper_json(
    payload: Union[str, Dict[str, Any], Sequence[Dict[str, Any]]],
) -> Union[Dict[str, Any], List[Dict[str, Any]]]:
    """
    Imports local offline bookmarklet JSON clip(s) (`title`, `authors`, `year`,
    `doi`/`DOI`, `url`/`URL`, `journal`, `quote`) into `ReferenceItem`-compatible
    dictionaries with zero network calls.
    - Single JSON object -> returns a single `ReferenceItem` dict.
    - JSON array or `{"items": [...]}` / `{"clips": [...]}` -> returns a list of dicts.
    """
    if isinstance(payload, str):
        raw = payload.lstrip("\ufeff").strip()
        if not raw:
            raise ValueError("Bookmarklet clipper JSON payload is empty.")
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as exc:
            log_suppressed(_logger, "Failed parsing bookmarklet clipper JSON", exc)
            raise ValueError(f"Invalid bookmarklet clipper JSON: {exc}") from exc
    else:
        decoded = payload

    if isinstance(decoded, list):
        return [_normalize_single_clip(item) for item in decoded]
    if isinstance(decoded, dict):
        if isinstance(decoded.get("items"), list):
            return [_normalize_single_clip(item) for item in decoded["items"]]
        if isinstance(decoded.get("clips"), list):
            return [_normalize_single_clip(item) for item in decoded["clips"]]
        return _normalize_single_clip(decoded)
    raise ValueError(f"Unsupported bookmarklet clipper payload type: {type(decoded).__name__}")


def generate_offline_bookmarklet_js() -> str:
    """
    Generates a 100% offline browser bookmarklet (`javascript:...`) that scrapes
    citation metadata (`citation_*` / `DC.*` / `og:*` meta tags, title, URL, and
    highlighted selection quote) locally and downloads/copies a Multi-Writer JSON clip
    with zero remote server communication.
    """
    js_body = (
        "javascript:(function(){"
        "var m=function(n){var e=document.querySelector('meta[name=\"'+n+'\" i],meta[property=\"'+n+'\" i]');return e&&e.content?e.content.trim():'';};"
        "var ma=function(n){return Array.prototype.slice.call(document.querySelectorAll('meta[name=\"'+n+'\" i]')).map(function(e){return(e.content||'').trim();}).filter(Boolean);};"
        "var clip={"
        "title:m('citation_title')||m('DC.title')||m('og:title')||document.title||'',"
        "authors:ma('citation_author').length?ma('citation_author'):ma('DC.creator'),"
        "year:(m('citation_publication_date')||m('citation_date')||m('DC.date')||'').slice(0,4),"
        "doi:m('citation_doi')||m('DC.identifier')||'',"
        "journal:m('citation_journal_title')||m('citation_conference_title')||m('og:site_name')||'',"
        "volume:m('citation_volume'),number:m('citation_issue'),"
        "pages:m('citation_firstpage')?(m('citation_firstpage')+(m('citation_lastpage')?'-'+m('citation_lastpage'):'')):'',"
        "url:location.href,"
        "quote:(window.getSelection?String(window.getSelection()):'').trim()"
        "};"
        "var out=JSON.stringify(clip,null,2);"
        "if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(out).catch(function(){});}"
        "var b=new Blob([out],{type:'application/json'});"
        "var a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='multi_writer_clip.json';a.click();"
        "})();"
    )
    return js_body


__all__ = [
    "BUILTIN_CSL_STYLES",
    "OfflineCslEngine",
    "parse_bookmarklet_clipper_json",
    "generate_offline_bookmarklet_js",
]
