"""
Project management and document hierarchy for Multi-Writer.
Supports Scrivener-style binder hierarchies, metadata, snapshots, and persistence.
"""

import os
import json
import uuid
import time
import shutil
from typing import Dict, List, Optional, Any
from .recovery import atomic_write
from .security import PathSecurity, IntegrityAuditor


class BinderItem:
    def __init__(self, item_id: str, title: str, item_type: str = "text",
                 parent_id: Optional[str] = None, children: Optional[List[str]] = None,
                 synopsis: str = "", notes: str = "", status: str = "To Do",
                 label: str = "None", target_words: int = 0):
        self.id = item_id
        self.title = title
        self.type = item_type  # 'folder', 'text', 'character', 'location', 'research', 'trash'
        self.parent_id = parent_id
        self.children = children if children is not None else []
        self.synopsis = synopsis
        self.notes = notes
        self.status = status  # 'To Do', 'In Progress', 'First Draft', 'Revised', 'Final'
        self.label = label    # 'Idea', 'Chapter', 'Scene', 'Important', 'Note'
        self.target_words = target_words
        self.created_at = time.time()
        self.updated_at = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "type": self.type,
            "parent_id": self.parent_id,
            "children": self.children,
            "synopsis": self.synopsis,
            "notes": self.notes,
            "status": self.status,
            "label": self.label,
            "target_words": self.target_words,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BinderItem":
        item = cls(
            item_id=data.get("id", str(uuid.uuid4())),
            title=data.get("title", "Untitled"),
            item_type=data.get("type", "text"),
            parent_id=data.get("parent_id"),
            children=data.get("children", []),
            synopsis=data.get("synopsis", ""),
            notes=data.get("notes", ""),
            status=data.get("status", "To Do"),
            label=data.get("label", "None"),
            target_words=data.get("target_words", 0),
        )
        item.created_at = data.get("created_at", time.time())
        item.updated_at = data.get("updated_at", time.time())
        return item


class MultiWriterProject:
    """Represents a unified manuscript, research library, and plot project."""

    def __init__(self, root_dir: str):
        self.root_dir = os.path.abspath(root_dir)
        self.docs_dir = os.path.join(self.root_dir, "docs")
        self.snapshots_dir = os.path.join(self.root_dir, "snapshots")
        self.assets_dir = os.path.join(self.root_dir, "assets")
        self.meta_file = os.path.join(self.root_dir, "project.json")
        self.binder_file = os.path.join(self.root_dir, "binder.json")
        self.plottr_file = os.path.join(self.root_dir, "plottr.json")
        self.references_file = os.path.join(self.root_dir, "references.json")
        self.characters_file = os.path.join(self.root_dir, "characters.json")

        self.title = "Untitled Project"
        self.author = "Author"
        self.target_word_count = 50000
        self.created_at = time.time()
        self.items: Dict[str, BinderItem] = {}
        self.root_item_ids: List[str] = []

    def initialize_new(self, title: str = "New Manuscript", template: str = "novel"):
        """Initializes a new project directory structure with templates."""
        os.makedirs(self.docs_dir, exist_ok=True)
        os.makedirs(self.snapshots_dir, exist_ok=True)
        os.makedirs(self.assets_dir, exist_ok=True)

        self.title = title
        self.items = {}
        self.root_item_ids = []

        if template == "novel":
            self._setup_novel_template()
        elif template == "academic":
            self._setup_academic_template()
        else:
            self._setup_blank_template()

        self.save()

    def _setup_novel_template(self):
        # 1. Manuscript Root
        manuscript = self.add_item("Manuscript", item_type="folder")
        ch1 = self.add_item("Chapter 1", item_type="folder", parent_id=manuscript.id)
        sc1 = self.add_item("Scene 1 - The Hook", item_type="text", parent_id=ch1.id,
                            synopsis="Introduce the protagonist and the inciting event.")
        self.save_text(sc1.id, "# Scene 1: The Hook\n\nThe morning sun cut through the blinds...")

        sc2 = self.add_item("Scene 2 - The Disruption", item_type="text", parent_id=ch1.id,
                            synopsis="The ordinary world changes.")
        self.save_text(sc2.id, "# Scene 2: The Disruption\n\nNothing would ever be the same...")

        # 2. Characters
        chars = self.add_item("Characters", item_type="folder")
        c1 = self.add_item("Protagonist", item_type="character", parent_id=chars.id,
                           synopsis="The hero driven by an internal wound and external goal.")
        self.save_text(c1.id, "# Protagonist Profile\n\n- **Name**: Alex Vance\n- **Goal**: Uncover the truth\n- **Flaw**: Overly distrustful")

        # 3. World & Places
        places = self.add_item("Locations & World", item_type="folder")
        p1 = self.add_item("The Archive Tower", item_type="location", parent_id=places.id)
        self.save_text(p1.id, "# The Archive Tower\n\nA monolithic glass and stone spire where forgotten records are housed.")

        # 4. Research & Notes
        self.add_item("Research & Notes", item_type="folder")
        # 5. Trash
        self.add_item("Trash", item_type="trash")

    def _setup_academic_template(self):
        manuscript = self.add_item("Paper Draft", item_type="folder")
        intro = self.add_item("1. Introduction", item_type="text", parent_id=manuscript.id,
                              synopsis="Background, problem statement, research questions.")
        self.save_text(intro.id, "# 1. Introduction\n\nUnderstanding large-scale systems requires rigorous empirical evaluation [@smith2023].\n\n$$\\lim_{n \\to \\infty} \\frac{1}{n} \\sum_{i=1}^n X_i = \\mu$$\n")

        lit = self.add_item("2. Related Work", item_type="text", parent_id=manuscript.id)
        self.save_text(lit.id, "# 2. Related Work\n\nPrior studies have demonstrated...")

        method = self.add_item("3. Methodology", item_type="text", parent_id=manuscript.id)
        self.save_text(method.id, "# 3. Methodology\n\nWe formalize the experimental protocol as follows:\n\n```mermaid\ngraph TD\n    A[Input Data] --> B[Preprocessing]\n    B --> C[Model Training]\n    C --> D[Evaluation]\n```\n")

        results = self.add_item("4. Results & Discussion", item_type="text", parent_id=manuscript.id)
        self.save_text(results.id, "# 4. Results & Discussion\n\nTable 1 summarizes empirical benchmarks.\n")

        conclusion = self.add_item("5. Conclusion", item_type="text", parent_id=manuscript.id)
        self.save_text(conclusion.id, "# 5. Conclusion\n\nIn this work, we presented...")

        self.add_item("Literature & BibTeX", item_type="folder")
        self.add_item("Supplementary Data", item_type="folder")
        self.add_item("Trash", item_type="trash")

    def _setup_blank_template(self):
        root = self.add_item("Draft", item_type="folder")
        doc = self.add_item("Untitled Document", item_type="text", parent_id=root.id)
        self.save_text(doc.id, "# Untitled\n\nStart writing here...")
        self.add_item("Notes", item_type="folder")
        self.add_item("Trash", item_type="trash")

    def add_item(self, title: str, item_type: str = "text", parent_id: Optional[str] = None,
                 synopsis: str = "", target_words: int = 0) -> BinderItem:
        item_id = str(uuid.uuid4())
        item = BinderItem(
            item_id=item_id,
            title=title,
            item_type=item_type,
            parent_id=parent_id,
            synopsis=synopsis,
            target_words=target_words
        )
        self.items[item_id] = item

        if parent_id and parent_id in self.items:
            self.items[parent_id].children.append(item_id)
        else:
            self.root_item_ids.append(item_id)

        # Create empty file if text/character/location
        if item_type in ["text", "character", "location", "research"]:
            self.save_text(item_id, f"# {title}\n\n")

        return item

    def delete_item(self, item_id: str, permanent: bool = False):
        if item_id not in self.items:
            return

        item = self.items[item_id]
        trash_id = self.get_trash_folder_id()

        if not permanent and trash_id and item.parent_id != trash_id and item.type != "trash":
            # Move to trash
            self.move_item(item_id, trash_id)
            return

        # Permanent deletion: delete children recursively
        for child_id in list(item.children):
            self.delete_item(child_id, permanent=True)

        if item.parent_id and item.parent_id in self.items:
            if item_id in self.items[item.parent_id].children:
                self.items[item.parent_id].children.remove(item_id)
        elif item_id in self.root_item_ids:
            self.root_item_ids.remove(item_id)

        # Remove file
        doc_path = os.path.join(self.docs_dir, f"{item_id}.md")
        if os.path.exists(doc_path):
            os.remove(doc_path)

        del self.items[item_id]

    def move_item(self, item_id: str, new_parent_id: Optional[str], index: Optional[int] = None):
        if item_id not in self.items:
            return
        item = self.items[item_id]

        # Remove from old parent
        if item.parent_id and item.parent_id in self.items:
            if item_id in self.items[item.parent_id].children:
                self.items[item.parent_id].children.remove(item_id)
        elif item_id in self.root_item_ids:
            self.root_item_ids.remove(item_id)

        item.parent_id = new_parent_id
        if new_parent_id and new_parent_id in self.items:
            new_parent = self.items[new_parent_id]
            if index is not None and 0 <= index <= len(new_parent.children):
                new_parent.children.insert(index, item_id)
            else:
                new_parent.children.append(item_id)
        else:
            if index is not None and 0 <= index <= len(self.root_item_ids):
                self.root_item_ids.insert(index, item_id)
            else:
                self.root_item_ids.append(item_id)

    def get_trash_folder_id(self) -> Optional[str]:
        for item_id, item in self.items.items():
            if item.type == "trash":
                return item_id
        return None

    def get_text(self, item_id: str) -> str:
        safe_id = PathSecurity.sanitize_filename(item_id)
        doc_path = PathSecurity.safe_join(self.docs_dir, f"{safe_id}.md")
        if os.path.exists(doc_path):
            try:
                with open(doc_path, "r", encoding="utf-8") as f:
                    return f.read()
            except Exception:
                return ""
        return ""

    def save_text(self, item_id: str, text: str):
        os.makedirs(self.docs_dir, exist_ok=True)
        safe_id = PathSecurity.sanitize_filename(item_id)
        doc_path = PathSecurity.safe_join(self.docs_dir, f"{safe_id}.md")
        atomic_write(doc_path, text)
        if item_id in self.items:
            self.items[item_id].updated_at = time.time()

    def get_word_count(self, item_id: str) -> int:
        text = self.get_text(item_id)
        return len(text.split())

    def get_composite_text(self, item_ids: List[str]) -> str:
        """Concatenates texts of multiple binder items (Scrivenings composite view)."""
        chunks = []
        for i_id in item_ids:
            if i_id in self.items and self.items[i_id].type != "folder":
                text = self.get_text(i_id).strip()
                if text:
                    chunks.append(text)
        return "\n\n---\n\n".join(chunks)

    def get_all_descendant_ids(self, parent_id: str) -> List[str]:
        """Gets all descendants of a binder item in depth-first order."""
        res = []
        if parent_id not in self.items:
            return res
        for child_id in self.items[parent_id].children:
            res.append(child_id)
            res.extend(self.get_all_descendant_ids(child_id))
        return res

    def get_manuscript_total_words(self) -> int:
        total = 0
        for item_id, item in self.items.items():
            if item.type not in ["folder", "trash"]:
                total += self.get_word_count(item_id)
        return total

    # --- Snapshots System ---
    def take_snapshot(self, item_id: str, note: str = "") -> str:
        """Captures a snapshot version of the document."""
        if item_id not in self.items:
            raise ValueError(f"Item {item_id} not found")
        item_dir = os.path.join(self.snapshots_dir, item_id)
        os.makedirs(item_dir, exist_ok=True)

        snapshot_id = f"snap_{int(time.time() * 1000)}"
        content = self.get_text(item_id)
        snap_meta = {
            "id": snapshot_id,
            "timestamp": time.time(),
            "date_str": time.strftime("%Y-%m-%d %H:%M:%S"),
            "note": note,
            "words": len(content.split())
        }

        with open(os.path.join(item_dir, f"{snapshot_id}.txt"), "w", encoding="utf-8") as f:
            f.write(content)
        atomic_write(os.path.join(item_dir, f"{snapshot_id}.json"), json.dumps(snap_meta, indent=2))

        return snapshot_id

    def list_snapshots(self, item_id: str) -> List[Dict[str, Any]]:
        safe_id = PathSecurity.sanitize_filename(item_id)
        item_dir = PathSecurity.safe_join(self.snapshots_dir, safe_id)
        if not os.path.exists(item_dir):
            return []
        snaps = []
        for fname in sorted(os.listdir(item_dir), reverse=True):
            if fname.endswith(".json"):
                try:
                    with open(os.path.join(item_dir, fname), "r", encoding="utf-8") as f:
                        snaps.append(json.load(f))
                except Exception:
                    pass
        return snaps

    def get_snapshot_text(self, item_id: str, snapshot_id: str) -> str:
        safe_id = PathSecurity.sanitize_filename(item_id)
        safe_snap = PathSecurity.sanitize_filename(snapshot_id)
        snap_file = PathSecurity.safe_join(self.snapshots_dir, safe_id, f"{safe_snap}.txt")
        if os.path.exists(snap_file):
            with open(snap_file, "r", encoding="utf-8") as f:
                return f.read()
        return ""

    def restore_snapshot(self, item_id: str, snapshot_id: str):
        text = self.get_snapshot_text(item_id, snapshot_id)
        self.take_snapshot(item_id, note="Auto-snapshot before restore")
        self.save_text(item_id, text)

    # --- Persistence ---
    def save(self):
        """Saves project metadata and binder structure to disk atomically."""
        os.makedirs(self.root_dir, exist_ok=True)
        meta = {
            "title": self.title,
            "author": self.author,
            "target_word_count": self.target_word_count,
            "created_at": self.created_at,
            "updated_at": time.time()
        }
        atomic_write(self.meta_file, json.dumps(meta, indent=2))

        binder_data = {
            "root_item_ids": self.root_item_ids,
            "items": {k: v.to_dict() for k, v in self.items.items()}
        }
        atomic_write(self.binder_file, json.dumps(binder_data, indent=2))

    def load(self):
        """Loads project from directory."""
        if os.path.exists(self.meta_file):
            with open(self.meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
                self.title = meta.get("title", "Untitled Project")
                self.author = meta.get("author", "Author")
                self.target_word_count = meta.get("target_word_count", 50000)
                self.created_at = meta.get("created_at", time.time())

        if os.path.exists(self.binder_file):
            with open(self.binder_file, "r", encoding="utf-8") as f:
                binder_data = json.load(f)
                self.root_item_ids = binder_data.get("root_item_ids", [])
                self.items = {
                    k: BinderItem.from_dict(v)
                    for k, v in binder_data.get("items", {}).items()
                }
