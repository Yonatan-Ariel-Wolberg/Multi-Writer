"""
Tabular Dataset Model and High-Performance Parsers.
Handles CSV, TSV, and Excel (.xlsx, .xls) files with zero external dependencies.
Provides statistical profiling, column type inference, filtering, and aggregations.
"""

import os
import csv
import io
import math
import re
import html
import zipfile
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional, Tuple, Callable
from dataclasses import dataclass


@dataclass
class ColumnMetadata:
    name: str
    data_type: str  # 'numeric', 'text', 'date', 'boolean'
    total_count: int
    null_count: int
    unique_count: int
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    mean: Optional[float] = None
    median: Optional[float] = None
    std_dev: Optional[float] = None

    def summary_string(self) -> str:
        if self.data_type == "numeric":
            mn = f"{self.min_val:.2f}" if self.min_val is not None else "-"
            mx = f"{self.max_val:.2f}" if self.max_val is not None else "-"
            avg = f"{self.mean:.2f}" if self.mean is not None else "-"
            med = f"{self.median:.2f}" if self.median is not None else "-"
            return f"Numeric (n={self.total_count}, null={self.null_count}) | Min: {mn}, Max: {mx}, Mean: {avg}, Median: {med}"
        else:
            return f"{self.data_type.capitalize()} (n={self.total_count}, null={self.null_count}, unique={self.unique_count})"


class TabularDataset:
    """In-memory representation of a tabular dataset with analytical operations."""

    def __init__(self, name: str, columns: List[str], rows: List[List[Any]]):
        self.name = name
        self.columns = list(columns)
        self.rows = [list(r) for r in rows]
        self.col_types: Dict[str, str] = {}
        self._stats_cache: Dict[str, ColumnMetadata] = {}
        self._infer_column_types()

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def col_count(self) -> int:
        return len(self.columns)

    def _infer_column_types(self):
        """Infers data types for each column based on values."""
        self.col_types.clear()
        self._stats_cache.clear()
        for idx, col in enumerate(self.columns):
            sample_vals = [r[idx] for r in self.rows if idx < len(r) and r[idx] not in (None, "", "NA", "NaN", "null")]
            if not sample_vals:
                self.col_types[col] = "text"
                continue

            num_numeric = 0
            num_bool = 0
            num_date = 0
            for v in sample_vals:
                if isinstance(v, (int, float)):
                    num_numeric += 1
                elif isinstance(v, bool):
                    num_bool += 1
                elif isinstance(v, str):
                    clean = v.strip()
                    if clean.lower() in ("true", "false", "yes", "no"):
                        num_bool += 1
                    elif self._is_numeric_str(clean):
                        num_numeric += 1
                    elif self._is_date_str(clean):
                        num_date += 1

            total = len(sample_vals)
            if num_numeric / total >= 0.7:
                self.col_types[col] = "numeric"
            elif num_bool / total >= 0.7:
                self.col_types[col] = "boolean"
            elif num_date / total >= 0.7:
                self.col_types[col] = "date"
            else:
                self.col_types[col] = "text"

    @staticmethod
    def _is_numeric_str(s: str) -> bool:
        try:
            float(s.replace(",", ""))
            return True
        except ValueError:
            return False

    @staticmethod
    def _is_date_str(s: str) -> bool:
        # Check standard date patterns: YYYY-MM-DD, MM/DD/YYYY, etc.
        patterns = [
            r'^\d{4}-\d{1,2}-\d{1,2}$',
            r'^\d{1,2}/\d{1,2}/\d{4}$',
            r'^\d{1,2}-\d{1,2}-\d{4}$',
            r'^\d{4}/\d{1,2}/\d{1,2}$'
        ]
        return any(re.match(p, s) for p in patterns)

    def get_column_values(self, col_name: str) -> List[Any]:
        if col_name not in self.columns:
            return []
        idx = self.columns.index(col_name)
        return [r[idx] if idx < len(r) else None for r in self.rows]

    def get_numeric_values(self, col_name: str) -> List[float]:
        raw_vals = self.get_column_values(col_name)
        nums = []
        for v in raw_vals:
            if v is None:
                continue
            if isinstance(v, (int, float)):
                nums.append(float(v))
            elif isinstance(v, str):
                try:
                    nums.append(float(v.replace(",", "").strip()))
                except ValueError:
                    pass
        return nums

    def get_stats(self, col_name: str) -> ColumnMetadata:
        if col_name in self._stats_cache:
            return self._stats_cache[col_name]

        vals = self.get_column_values(col_name)
        col_type = self.col_types.get(col_name, "text")
        null_count = sum(1 for v in vals if v in (None, "", "NA", "NaN", "null"))
        unique_count = len(set(v for v in vals if v is not None))
        total_count = len(vals)

        if col_type == "numeric":
            nums = self.get_numeric_values(col_name)
            if nums:
                min_v = min(nums)
                max_v = max(nums)
                mean_v = sum(nums) / len(nums)
                sorted_nums = sorted(nums)
                n = len(sorted_nums)
                median_v = (sorted_nums[n // 2] if n % 2 == 1 else (sorted_nums[n // 2 - 1] + sorted_nums[n // 2]) / 2.0)
                variance = sum((x - mean_v) ** 2 for x in nums) / (n if n > 1 else 1)
                std_dev = math.sqrt(variance)
            else:
                min_v = max_v = mean_v = median_v = std_dev = None
            meta = ColumnMetadata(
                name=col_name,
                data_type="numeric",
                total_count=total_count,
                null_count=null_count,
                unique_count=unique_count,
                min_val=min_v,
                max_val=max_v,
                mean=mean_v,
                median=median_v,
                std_dev=std_dev
            )
        else:
            meta = ColumnMetadata(
                name=col_name,
                data_type=col_type,
                total_count=total_count,
                null_count=null_count,
                unique_count=unique_count
            )

        self._stats_cache[col_name] = meta
        return meta

    def sort_by(self, col_name: str, ascending: bool = True) -> 'TabularDataset':
        if col_name not in self.columns:
            return self
        idx = self.columns.index(col_name)
        is_num = self.col_types.get(col_name) == "numeric"

        def sort_key(row):
            if idx >= len(row):
                return (1, 0)
            v = row[idx]
            if v is None or v == "":
                return (1, 0)
            if is_num:
                try:
                    return (0, float(str(v).replace(",", "")))
                except ValueError:
                    return (1, 0)
            return (0, str(v).lower())

        sorted_rows = sorted(self.rows, key=sort_key, reverse=not ascending)
        return TabularDataset(self.name, self.columns, sorted_rows)

    def filter_rows(self, predicate: Callable[[Dict[str, Any]], bool]) -> 'TabularDataset':
        filtered = []
        for r in self.rows:
            row_dict = {col: (r[i] if i < len(r) else None) for i, col in enumerate(self.columns)}
            if predicate(row_dict):
                filtered.append(r)
        return TabularDataset(f"{self.name} (Filtered)", self.columns, filtered)

    def aggregate(self, group_by_col: str, measure_col: str, agg_func: str = "sum") -> Dict[str, float]:
        """Tableau-style aggregation grouping measure by dimension."""
        if group_by_col not in self.columns:
            return {}

        grp_idx = self.columns.index(group_by_col)
        m_idx = self.columns.index(measure_col) if measure_col in self.columns else -1

        groups: Dict[str, List[float]] = {}
        for r in self.rows:
            g_val = str(r[grp_idx]) if grp_idx < len(r) and r[grp_idx] is not None else "(Blank)"
            if g_val not in groups:
                groups[g_val] = []
            
            if agg_func == "count":
                groups[g_val].append(1.0)
            elif m_idx >= 0 and m_idx < len(r):
                raw = r[m_idx]
                try:
                    val = float(str(raw).replace(",", "").strip())
                    groups[g_val].append(val)
                except (ValueError, TypeError):
                    pass

        result = {}
        for k, vals in groups.items():
            if not vals:
                result[k] = 0.0
                continue
            if agg_func == "sum":
                result[k] = sum(vals)
            elif agg_func == "mean":
                result[k] = sum(vals) / len(vals)
            elif agg_func == "median":
                s = sorted(vals)
                n = len(s)
                result[k] = s[n // 2] if n % 2 == 1 else (s[n // 2 - 1] + s[n // 2]) / 2.0
            elif agg_func == "min":
                result[k] = min(vals)
            elif agg_func == "max":
                result[k] = max(vals)
            elif agg_func == "count":
                result[k] = float(len(vals))
            else:
                result[k] = sum(vals)
        return result

    def cross_tabulate(self, row_dim: str, col_dim: str, measure_col: Optional[str] = None, agg_func: str = "count") -> Tuple[List[str], List[str], List[List[float]]]:
        """Produces a 2D cross-tabulation matrix for Tableau Heatmaps and pivot tables."""
        if row_dim not in self.columns or col_dim not in self.columns:
            return [], [], []

        r_idx = self.columns.index(row_dim)
        c_idx = self.columns.index(col_dim)
        m_idx = self.columns.index(measure_col) if measure_col and measure_col in self.columns else -1

        row_headers = sorted(list(set(str(r[r_idx]) for r in self.rows if r_idx < len(r) and r[r_idx] is not None)))
        col_headers = sorted(list(set(str(r[c_idx]) for r in self.rows if c_idx < len(r) and r[c_idx] is not None)))

        cell_buckets: Dict[Tuple[str, str], List[float]] = {}
        for r in self.rows:
            rh = str(r[r_idx]) if r_idx < len(r) and r[r_idx] is not None else "(Blank)"
            ch = str(r[c_idx]) if c_idx < len(r) and r[c_idx] is not None else "(Blank)"
            key = (rh, ch)
            if key not in cell_buckets:
                cell_buckets[key] = []
            if agg_func == "count" or m_idx == -1:
                cell_buckets[key].append(1.0)
            elif m_idx < len(r):
                try:
                    cell_buckets[key].append(float(str(r[m_idx]).replace(",", "").strip()))
                except (ValueError, TypeError):
                    pass

        matrix: List[List[float]] = []
        for rh in row_headers:
            row_vals = []
            for ch in col_headers:
                vals = cell_buckets.get((rh, ch), [])
                if not vals:
                    row_vals.append(0.0)
                elif agg_func == "mean":
                    row_vals.append(sum(vals) / len(vals))
                elif agg_func == "sum":
                    row_vals.append(sum(vals))
                elif agg_func == "min":
                    row_vals.append(min(vals))
                elif agg_func == "max":
                    row_vals.append(max(vals))
                else:
                    row_vals.append(float(len(vals)))
            matrix.append(row_vals)

        return row_headers, col_headers, matrix

    def head(self, n: int = 10) -> 'TabularDataset':
        return TabularDataset(f"{self.name} (Top {n})", self.columns, self.rows[:n])

    def set_cell(self, row_idx: int, col_idx: int, value: Any):
        """Sets a cell's value and invalidates cached column stats."""
        if 0 <= row_idx < len(self.rows) and 0 <= col_idx < len(self.columns):
            self.rows[row_idx][col_idx] = value
            self._stats_cache.clear()

    def add_row(self, row_values: Optional[List[Any]] = None, at_index: Optional[int] = None):
        """Appends or inserts a new row in the dataset."""
        if row_values is None:
            new_r = ["" for _ in range(len(self.columns))]
        else:
            new_r = list(row_values)
            while len(new_r) < len(self.columns):
                new_r.append("")
            new_r = new_r[:len(self.columns)]

        if at_index is not None and 0 <= at_index <= len(self.rows):
            self.rows.insert(at_index, new_r)
        else:
            self.rows.append(new_r)
        self._stats_cache.clear()

    def delete_row(self, row_idx: int) -> bool:
        """Deletes a row by index."""
        if 0 <= row_idx < len(self.rows):
            self.rows.pop(row_idx)
            self._stats_cache.clear()
            return True
        return False

    def add_column(self, col_name: str, default_value: Any = "", col_type: str = "text"):
        """Adds a new column to the dataset."""
        name = col_name.strip() or f"Col_{len(self.columns)+1}"
        if name in self.columns:
            name = f"{name}_{len(self.columns)+1}"
        self.columns.append(name)
        self.col_types[name] = col_type
        for r in self.rows:
            r.append(default_value)
        self._stats_cache.clear()

    def delete_column(self, col_name: str) -> bool:
        """Removes a column from the dataset."""
        if col_name in self.columns and len(self.columns) > 1:
            idx = self.columns.index(col_name)
            self.columns.pop(idx)
            self.col_types.pop(col_name, None)
            for r in self.rows:
                if idx < len(r):
                    r.pop(idx)
            self._stats_cache.clear()
            return True
        return False

    def rename_column(self, old_name: str, new_name: str) -> bool:
        """Renames an existing column."""
        if old_name in self.columns and new_name.strip() and new_name not in self.columns:
            idx = self.columns.index(old_name)
            self.columns[idx] = new_name.strip()
            if old_name in self.col_types:
                self.col_types[new_name.strip()] = self.col_types.pop(old_name)
            self._stats_cache.clear()
            return True
        return False

    def evaluate_cell_formula(self, formula: str) -> Any:
        """Evaluates spreadsheet formulas like =SUM(A1:A5) or =AVERAGE(B1:B10)."""
        if not str(formula).startswith("="):
            return formula

        f = str(formula)[1:].strip()
        # Handle functions: SUM, AVERAGE, MEAN, MIN, MAX, COUNT
        m = re.match(r'^(SUM|AVERAGE|MEAN|MIN|MAX|COUNT)\(([A-Za-z0-9:]+)\)$', f, re.IGNORECASE)
        if m:
            func_name = m.group(1).upper()
            range_str = m.group(2)
            vals = self._get_cell_range_values(range_str)
            nums = [float(v) for v in vals if isinstance(v, (int, float)) or (isinstance(v, str) and TabularDataset._is_numeric_str(v))]
            if not nums:
                return 0.0 if func_name in ("SUM", "COUNT") else "N/A"
            if func_name == "SUM":
                return sum(nums)
            elif func_name in ("AVERAGE", "MEAN"):
                return sum(nums) / len(nums)
            elif func_name == "MIN":
                return min(nums)
            elif func_name == "MAX":
                return max(nums)
            elif func_name == "COUNT":
                return float(len(nums))

        # Handle arithmetic formulas e.g. =A1 + B1
        try:
            def repl_ref(match):
                coord = match.group(0)
                val = self._get_cell_by_coord(coord)
                try:
                    return str(float(val))
                except (ValueError, TypeError):
                    return "0.0"
            eval_expr = re.sub(r'[A-Za-z]+[0-9]+', repl_ref, f)
            if re.match(r'^[0-9\.\s\+\-\*\/\(\)]+$', eval_expr):
                return eval(eval_expr, {"__builtins__": None}, {})
        except Exception:
            pass

        return formula

    def _get_cell_by_coord(self, coord: str) -> Any:
        m = re.match(r'^([A-Za-z]+)([0-9]+)$', coord)
        if not m:
            return None
        col_letters = m.group(1).upper()
        row_num = int(m.group(2)) - 1
        col_idx = TabularDataLoader._col_letters_to_index(col_letters)
        if 0 <= row_num < len(self.rows) and 0 <= col_idx < len(self.columns):
            return self.rows[row_num][col_idx]
        return None

    def _get_cell_range_values(self, range_str: str) -> List[Any]:
        if ":" in range_str:
            start_c, end_c = range_str.split(":", 1)
            m1 = re.match(r'^([A-Za-z]+)([0-9]+)$', start_c.strip())
            m2 = re.match(r'^([A-Za-z]+)([0-9]+)$', end_c.strip())
            if m1 and m2:
                c1 = TabularDataLoader._col_letters_to_index(m1.group(1).upper())
                r1 = int(m1.group(2)) - 1
                c2 = TabularDataLoader._col_letters_to_index(m2.group(1).upper())
                r2 = int(m2.group(2)) - 1
                r_start, r_end = min(r1, r2), max(r1, r2)
                c_start, c_end = min(c1, c2), max(c1, c2)
                vals = []
                for r in range(r_start, r_end + 1):
                    for c in range(c_start, c_end + 1):
                        if 0 <= r < len(self.rows) and 0 <= c < len(self.columns):
                            vals.append(self.rows[r][c])
                return vals
        else:
            val = self._get_cell_by_coord(range_str.strip())
            return [val] if val is not None else []
        return []


class TabularDataLoader:
    """Universal reader for CSV, TSV, and Excel spreadsheets with zero external dependencies."""

    @classmethod
    def load_file(cls, file_path: str, sheet_name: Optional[str] = None) -> TabularDataset:
        ext = os.path.splitext(file_path)[1].lower()
        base_name = os.path.basename(file_path)

        if ext in (".xlsx", ".xlsm", ".xltx"):
            return cls.load_excel(file_path, sheet_name=sheet_name)
        elif ext in (".tsv", ".tab"):
            return cls.load_csv_file(file_path, delimiter="\t", name=base_name)
        elif ext in (".csv", ".txt"):
            return cls.load_csv_file(file_path, delimiter=None, name=base_name)
        else:
            # Fallback attempt auto-detect delimiter
            return cls.load_csv_file(file_path, delimiter=None, name=base_name)

    @classmethod
    def load_csv_string(cls, content: str, delimiter: Optional[str] = None, name: str = "Dataset") -> TabularDataset:
        if not content.strip():
            return TabularDataset(name, [], [])

        if delimiter is None:
            # Auto-detect comma vs tab vs semicolon
            first_line = content.strip().split("\n")[0]
            if "\t" in first_line:
                delimiter = "\t"
            elif ";" in first_line and first_line.count(";") > first_line.count(","):
                delimiter = ";"
            else:
                delimiter = ","

        reader = csv.reader(io.StringIO(content), delimiter=delimiter)
        rows = list(reader)
        if not rows:
            return TabularDataset(name, [], [])

        columns = [c.strip() for c in rows[0]]
        # Handle duplicates in column headers
        seen_cols = {}
        unique_cols = []
        for c in columns:
            col_name = c if c else "Column"
            if col_name in seen_cols:
                seen_cols[col_name] += 1
                unique_cols.append(f"{col_name}_{seen_cols[col_name]}")
            else:
                seen_cols[col_name] = 1
                unique_cols.append(col_name)

        data_rows = rows[1:]
        return TabularDataset(name, unique_cols, data_rows)

    @classmethod
    def load_csv_file(cls, path: str, delimiter: Optional[str] = None, name: Optional[str] = None) -> TabularDataset:
        if not os.path.isfile(path):
            raise FileNotFoundError(f"File not found: {path}")

        name = name or os.path.basename(path)
        # Try UTF-8 first, fallback to latin-1
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except Exception:
            with open(path, "r", encoding="latin-1", errors="replace") as f:
                content = f.read()

        return cls.load_csv_string(content, delimiter=delimiter, name=name)

    @classmethod
    def get_sheet_names(cls, excel_path: str) -> List[str]:
        """Lists sheet names in an Excel .xlsx workbook without dependencies."""
        if not os.path.isfile(excel_path):
            return []

        try:
            with zipfile.ZipFile(excel_path, 'r') as z:
                if 'xl/workbook.xml' not in z.namelist():
                    return []
                wb_xml = z.read('xl/workbook.xml')
                root = ET.fromstring(wb_xml)
                ns = {'main': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
                sheets = root.findall('.//main:sheet', ns) or root.findall('.//{*}sheet')
                names = [s.attrib.get('name', f"Sheet{i+1}") for i, s in enumerate(sheets)]
                return names if names else ["Sheet1"]
        except Exception:
            return ["Sheet1"]

    @classmethod
    def load_excel(cls, excel_path: str, sheet_name: Optional[str] = None) -> TabularDataset:
        """
        Pure Python Excel (.xlsx) OpenXML parser.
        Extracts shared strings, cell values, and column headers with zero third-party dependencies.
        """
        if not os.path.isfile(excel_path):
            raise FileNotFoundError(f"Excel file not found: {excel_path}")

        file_name = os.path.basename(excel_path)
        sheet_names = cls.get_sheet_names(excel_path)
        target_sheet = sheet_name if sheet_name and sheet_name in sheet_names else (sheet_names[0] if sheet_names else "Sheet1")

        with zipfile.ZipFile(excel_path, 'r') as z:
            # 1. Parse Shared Strings table
            shared_strings: List[str] = []
            if 'xl/sharedStrings.xml' in z.namelist():
                ss_root = ET.fromstring(z.read('xl/sharedStrings.xml'))
                for si in ss_root.findall('.//{*}si'):
                    # Accumulate text from all <t> children (handles formatted runs)
                    text_parts = [t.text or "" for t in si.findall('.//{*}t')]
                    shared_strings.append("".join(text_parts))

            # 2. Map sheet name to XML file
            sheet_file = 'xl/worksheets/sheet1.xml'
            try:
                wb_root = ET.fromstring(z.read('xl/workbook.xml'))
                rel_root = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
                rel_map = {r.attrib['Id']: r.attrib['Target'] for r in rel_root.findall('.//{*}Relationship')}
                for s in wb_root.findall('.//{*}sheet'):
                    if s.attrib.get('name') == target_sheet:
                        r_id = s.attrib.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                        if r_id and r_id in rel_map:
                            target = rel_map[r_id]
                            if not target.startswith('xl/'):
                                sheet_file = f"xl/{target.lstrip('/')}"
                            else:
                                sheet_file = target
                        break
            except Exception:
                pass

            if sheet_file not in z.namelist():
                # Fallback to sheet1.xml or first available sheet XML
                for n in z.namelist():
                    if n.startswith('xl/worksheets/sheet') and n.endswith('.xml'):
                        sheet_file = n
                        break

            # 3. Parse Worksheet data
            ws_root = ET.fromstring(z.read(sheet_file))
            raw_rows: List[Dict[int, Any]] = []
            max_col_idx = 0

            for row_el in ws_root.findall('.//{*}row'):
                col_dict: Dict[int, Any] = {}
                for cell in row_el.findall('.//{*}c'):
                    ref = cell.attrib.get('r', '')
                    col_letters = "".join(filter(str.isalpha, ref))
                    col_num = cls._col_letters_to_index(col_letters) if col_letters else len(col_dict)
                    if col_num > max_col_idx:
                        max_col_idx = col_num

                    cell_type = cell.attrib.get('t', 'n')
                    val_el = cell.find('.//{*}v')
                    raw_val = val_el.text if val_el is not None else ""

                    if cell_type == 's':  # Shared string
                        try:
                            s_idx = int(raw_val)
                            final_val = shared_strings[s_idx] if s_idx < len(shared_strings) else ""
                        except (ValueError, IndexError):
                            final_val = raw_val
                    elif cell_type == 'b':  # Boolean
                        final_val = (raw_val == '1')
                    elif cell_type == 'inlineStr':
                        is_el = cell.find('.//{*}t')
                        final_val = is_el.text if is_el is not None else ""
                    else:  # Number or raw text
                        try:
                            if '.' in raw_val or 'e' in raw_val.lower():
                                final_val = float(raw_val)
                            elif raw_val:
                                final_val = int(raw_val)
                            else:
                                final_val = ""
                        except ValueError:
                            final_val = raw_val

                    col_dict[col_num] = final_val

                if col_dict:
                    raw_rows.append(col_dict)

        if not raw_rows:
            return TabularDataset(f"{file_name} ({target_sheet})", [], [])

        # Convert sparse dicts to rectangular grid
        total_cols = max_col_idx + 1
        grid = []
        for r_dict in raw_rows:
            row_arr = [r_dict.get(c, "") for c in range(total_cols)]
            grid.append(row_arr)

        headers = [str(grid[0][c]).strip() or f"Col_{c+1}" for c in range(total_cols)]
        data = grid[1:]
        return TabularDataset(f"{file_name} ({target_sheet})", headers, data)

    @staticmethod
    def _col_letters_to_index(letters: str) -> int:
        idx = 0
        for char in letters.upper():
            idx = idx * 26 + (ord(char) - ord('A') + 1)
        return max(0, idx - 1)

    @staticmethod
    def _col_index_to_letters(idx: int) -> str:
        res = ""
        idx += 1
        while idx > 0:
            idx, rem = divmod(idx - 1, 26)
            res = chr(65 + rem) + res
        return res

    @classmethod
    def save_csv(cls, dataset: TabularDataset, file_path: str, delimiter: str = ","):
        """Saves dataset to CSV or TSV file."""
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
        with open(file_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, delimiter=delimiter)
            writer.writerow(dataset.columns)
            for r in dataset.rows:
                writer.writerow(r)

    @classmethod
    def save_tsv(cls, dataset: TabularDataset, file_path: str):
        """Saves dataset to TSV file."""
        cls.save_csv(dataset, file_path, delimiter="\t")

    @classmethod
    def save_excel(cls, dataset: TabularDataset, file_path: str, sheet_name: str = "Sheet1"):
        """
        Pure Python OpenXML Excel (.xlsx) generator with zero external dependencies.
        Produces compliant, fully functional Microsoft Excel workbook.
        """
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
        with zipfile.ZipFile(file_path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            # [Content_Types].xml
            ct_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
                '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
                '  <Default Extension="xml" ContentType="application/xml"/>\n'
                '  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>\n'
                '  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>\n'
                '  <Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>\n'
                '</Types>'
            )
            z.writestr('[Content_Types].xml', ct_xml)

            # _rels/.rels
            rels_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>\n'
                '</Relationships>'
            )
            z.writestr('_rels/.rels', rels_xml)

            # xl/workbook.xml
            wb_xml = (
                f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">\n'
                f'  <sheets>\n'
                f'    <sheet name="{html.escape(sheet_name)}" sheetId="1" r:id="rId1"/>\n'
                f'  </sheets>\n'
                f'</workbook>'
            )
            z.writestr('xl/workbook.xml', wb_xml)

            # xl/_rels/workbook.xml.rels
            wb_rels = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                '  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>\n'
                '  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>\n'
                '</Relationships>'
            )
            z.writestr('xl/_rels/workbook.xml.rels', wb_rels)

            # Shared strings & Worksheet data
            shared_strings = []
            string_index = {}

            def get_str_id(s):
                if s not in string_index:
                    string_index[s] = len(shared_strings)
                    shared_strings.append(s)
                return string_index[s]

            sheet_rows = []
            # Header row
            h_cells = []
            for c_i, col in enumerate(dataset.columns):
                c_ref = f"{cls._col_index_to_letters(c_i)}1"
                s_id = get_str_id(str(col))
                h_cells.append(f'<c r="{c_ref}" t="s"><v>{s_id}</v></c>')
            sheet_rows.append(f'<row r="1">{"".join(h_cells)}</row>')

            # Data rows
            for r_i, r in enumerate(dataset.rows):
                row_num = r_i + 2
                cells = []
                for c_i, val in enumerate(r):
                    if val is None or val == "":
                        continue
                    c_ref = f"{cls._col_index_to_letters(c_i)}{row_num}"
                    if isinstance(val, (int, float)):
                        cells.append(f'<c r="{c_ref}"><v>{val}</v></c>')
                    elif isinstance(val, str) and TabularDataset._is_numeric_str(val):
                        cells.append(f'<c r="{c_ref}"><v>{val.replace(",", "").strip()}</v></c>')
                    elif isinstance(val, bool):
                        cells.append(f'<c r="{c_ref}" t="b"><v>{1 if val else 0}</v></c>')
                    else:
                        s_id = get_str_id(str(val))
                        cells.append(f'<c r="{c_ref}" t="s"><v>{s_id}</v></c>')
                sheet_rows.append(f'<row r="{row_num}">{"".join(cells)}</row>')

            ws_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">\n'
                f'  <sheetData>{"".join(sheet_rows)}</sheetData>\n'
                '</worksheet>'
            )
            z.writestr('xl/worksheets/sheet1.xml', ws_xml)

            # xl/sharedStrings.xml
            si_nodes = [f'<si><t>{html.escape(s)}</t></si>' for s in shared_strings]
            ss_xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="{len(shared_strings)}" uniqueCount="{len(shared_strings)}">\n'
                f'  {"".join(si_nodes)}\n'
                '</sst>'
            )
            z.writestr('xl/sharedStrings.xml', ss_xml)

    @classmethod
    def save_file(cls, dataset: TabularDataset, file_path: str):
        """Dispatches save based on file extension."""
        ext = os.path.splitext(file_path)[1].lower()
        if ext in (".xlsx", ".xlsm"):
            cls.save_excel(dataset, file_path)
        elif ext in (".tsv", ".tab"):
            cls.save_tsv(dataset, file_path)
        else:
            cls.save_csv(dataset, file_path)
