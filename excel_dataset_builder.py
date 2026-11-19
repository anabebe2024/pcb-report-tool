#!/usr/bin/env python
from __future__ import annotations

import argparse
import csv
import copy
import hashlib
import json
import re
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from measurement_data import extract_measurements, SCHEMA_VERSION, column_name as excel_column
from measurement_units import normalize as normalize_length_unit

DEFAULT_SOURCE = Path(r"E:\AI_TaskAndDemo\PCB数据整理\源数据2")
DEFAULT_OUTPUT = Path(r"E:\AI_TaskAndDemo\PCB数据整理\数据处理工具")
OUNCE_CONFIG_NAME = "pcb_ounce_thresholds.json"
DEFAULT_OUNCE_THRESHOLDS = [
    {"min_um": 0, "max_um": 35, "label": "0盎司"},
    {"min_um": 35, "max_um": 70, "label": "1盎司"},
    {"min_um": 70, "max_um": 105, "label": "2盎司"},
    {"min_um": 105, "max_um": 140, "label": "3盎司"},
    {"min_um": 140, "max_um": None, "label": "4盎司"},
]
DEFAULT_OUNCE_CONFIG = {
    "outer_thresholds": DEFAULT_OUNCE_THRESHOLDS,
    "inner_thresholds": DEFAULT_OUNCE_THRESHOLDS,
}
RESIN_KEYWORDS = ["树脂塞孔", "塞孔", "盖覆铜"]
MANUFACTURER_LABELS = ["厂家", "厂商", "制造商", "供应商", "板厂", "生产厂家", "加工厂", "测试机构", "检验机构"]
MANUFACTURER_SUFFIX_PATTERN = re.compile(
    r"([\u4e00-\u9fffA-Za-z0-9（）()·\-]{2,40}(?:有限公司|股份有限公司|科技有限公司|电路科技股份有限公司|电子有限公司|检测有限公司|测试有限公司|研究所|实验室))"
)

NS = {
    "a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}

TYPE_WORDS = ["半岛老化板", "评估板", "测试板", "试验板", "验证板", "老化板", "转接板", "载板", "母板", "子板"]
BANDAO_TYPE_MARKERS = ["半岛老化板", "半岛", "BIB"]
SN_PATTERN = r'(?<![A-Z0-9])GC((?!0000)[0-9]{4}(?:0[1-9]|1[0-2]))-((?:[A-Z]{1,4})?[0-9]+)(?![A-Z0-9])'


@dataclass
class StackupRow:
    row_order: int
    source_page: int
    row_label: str
    layer_type: str
    comparator: str
    requirement: str
    unit: str
    measured: str
    ounce_category: str
    anomaly_status: str
    metal_position: str
    status: str
    source_line: str
    remark: str = ""
    item_id: str = ""
    source_id: str = ""
    sheet: str = ""
    source_cell: str = ""
    source_row: int = 0
    requirement_cell: str = ""
    formula: str = ""
    raw_value: str | None = None
    diagnostic: str = ""


@dataclass
class ReportRow:
    row_id: str
    source_pdf: str
    relative_path: str
    document_dir: str
    review_md: str
    pcb_code: str
    pcb_code_raw: str
    project_name: str
    pcb_type: str
    date_yyyymm: str
    board_confidence: float
    metal_layer_count: int | None
    layer_count_category: str
    stack_summary: str
    stack_original_text: str
    stackup_preview: str
    stack_items: list[dict[str, Any]] = field(default_factory=list)
    stackup_table: list[StackupRow] = field(default_factory=list)
    needs_review: bool = False
    warnings: list[str] = field(default_factory=list)
    locked_fields: list[str] = field(default_factory=list)
    source_files: list[str] = field(default_factory=list)
    production_model: str = ""
    production_batch: str = ""
    delivery_quantity: str = ""
    resin_plug_category: str = ""
    manufacturer: str = ""
    hole_copper_tables: list[dict] = field(default_factory=list)
    solder_mask_tables: list[dict] = field(default_factory=list)
    sn_code: str = ""


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def col_to_index(cell_ref: str) -> int:
    letters = re.sub(r"[^A-Z]", "", cell_ref.upper())
    value = 0
    for ch in letters:
        value = value * 26 + (ord(ch) - 64)
    return value


def read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    values = []
    for si in root.findall("a:si", NS):
        texts = [node.text or "" for node in si.findall(".//a:t", NS)]
        values.append("".join(texts))
    return values


def read_sheet_map(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    workbook = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rid_to_target = {}
    for rel in rels.findall("rel:Relationship", NS):
        rid_to_target[rel.attrib["Id"]] = rel.attrib["Target"]
    sheets = []
    for sheet in workbook.findall(".//a:sheet", NS):
        name = sheet.attrib.get("name", "")
        rid = sheet.attrib.get(f"{{{NS['r']}}}id", "")
        target = rid_to_target.get(rid, "")
        if target and not target.startswith("xl/"):
            target = "xl/" + target.lstrip("/")
        sheets.append((name, target))
    return sheets


def cell_value(cell: ET.Element, shared: list[str]) -> str:
    ctype = cell.attrib.get("t", "")
    if ctype == "inlineStr":
        return "".join(node.text or "" for node in cell.findall(".//a:t", NS)).strip()
    value_node = cell.find("a:v", NS)
    if value_node is None or value_node.text is None:
        return ""
    raw = value_node.text
    if ctype == "s":
        try:
            return shared[int(raw)].strip()
        except Exception:
            return raw
    return raw.strip()


def read_sheet_rows(zf: zipfile.ZipFile, path: str, shared: list[str], max_rows: int = 260) -> list[list[str]]:
    root = ET.fromstring(zf.read(path))
    rows = []
    for row in root.findall(".//a:sheetData/a:row", NS)[:max_rows]:
        values = {}
        for cell in row.findall("a:c", NS):
            ref = cell.attrib.get("r", "")
            values[col_to_index(ref)] = cell_value(cell, shared)
        if values:
            max_col = max(values)
            actual_row = int(row.attrib.get("r", len(rows) + 1))
            while len(rows) < actual_row - 1:
                rows.append([])
            rows.append([values.get(idx, "") for idx in range(1, max_col + 1)])
    return rows


def normalize_label(value: str) -> str:
    return re.sub(r"[\s:：]+", "", value or "")


def next_value(row: list[str], idx: int) -> str:
    for value in row[idx + 1 : idx + 8]:
        if value not in {"", "/", "：", ":"}:
            return value
    return ""


def extract_key_values(rows_by_sheet: list[tuple[str, list[list[str]]]]) -> dict[str, str]:
    labels = {
        "客户型号": "pcb_code",
        "顾客型号": "pcb_code",
        "板名": "pcb_code",
        "生产型号": "production_model",
        "工程型号": "production_model",
        "生产批号": "production_batch",
        "生产批次": "production_batch",
        "层数": "layer_count",
        "交货数量": "delivery_quantity",
        "批次数量": "delivery_quantity",
    }
    values: dict[str, str] = {}
    for _sheet, rows in rows_by_sheet:
        for row in rows[:80]:
            for idx, cell in enumerate(row):
                key = labels.get(normalize_label(cell))
                if key and key not in values:
                    value = next_value(row, idx)
                    if key == "layer_count" and not re.fullmatch(r"\d+(?:\.0+)?", value or ""):
                        continue
                    if value:
                        values[key] = value
    return values


def clean_manufacturer(value: str) -> str:
    text = re.sub(r"\s+", "", str(value or ""))
    text = re.sub(r"^[：:;；,，/\-]+", "", text)
    text = re.sub(r"(报告|检验报告|测试报告|产品合格证|印制板|电路板|备注|批准|审核|制表).*$", "", text)
    return text[:60]


def extract_manufacturer(rows_by_sheet: list[tuple[str, list[list[str]]]]) -> str:
    candidates: list[str] = []
    for _sheet, rows in rows_by_sheet:
        for row in rows[:120]:
            for idx, cell in enumerate(row):
                text = str(cell or "").strip()
                if not text:
                    continue
                normalized = normalize_label(text)
                if any(label in normalized for label in MANUFACTURER_LABELS):
                    value = next_value(row, idx)
                    if value:
                        candidates.append(clean_manufacturer(value))
                for match in MANUFACTURER_SUFFIX_PATTERN.finditer(text):
                    candidates.append(clean_manufacturer(match.group(1)))
    filtered = []
    for value in candidates:
        if not value or value in filtered:
            continue
        if len(value) < 4 or any(skip in value for skip in ["客户型号", "生产型号", "判定", "要求"]):
            continue
        filtered.append(value)
    if not filtered:
        return ""
    return sorted(filtered, key=lambda item: (0 if ("公司" in item or "实验室" in item or "研究所" in item) else 1, -len(item)))[0]


def sn_candidates(source):
    import unicodedata
    text = ''.join('-' if unicodedata.category(char) == 'Pd' or char == '\u2212' else char
                   for char in str(source or '')).upper()
    text = re.sub(r'GC\s*(\d{6})\s*-\s*', r'GC\1-', text)
    return {'GC'+month+'-'+number for month,number in re.findall(SN_PATTERN, text)}


def extract_sn_code(pcb_code: str, *sources) -> str:
    """Extract GCYYYYMM-sequence, preferring one valid PCB report identifier."""
    primary = sn_candidates(pcb_code)
    if primary:
        return next(iter(primary)) if len(primary) == 1 else ""
    fallback = set().union(*(sn_candidates(source) for source in sources))
    return next(iter(fallback)) if len(fallback) == 1 else ""


def extract_project_name(pcb_code: str, production_model: str) -> str:
    sn = extract_sn_code(pcb_code)
    project_text = (pcb_code or '').upper().replace(sn, '', 1) if sn else pcb_code or ''
    matches = [m.group(1) for m in re.finditer(r"([A-Z]{2,}\d{2,}[A-Z0-9]*)", project_text)]
    matches = [value for value in matches if not re.fullmatch(r"(?:GC|6C)?\d{6}", value)]
    matches = [value for value in matches if not re.fullmatch(r"(?:BGA|CBGA|FBGA|LFBGA|QFN|QFP|CQFP|TQFP|LQFP|DIP|SOP|SSOP|TSSOP|CSOP|LCC|PLCC|PGA|SOT)\d+[A-Z0-9]*", value)]
    if matches:
        return matches[0]
    return production_model


def extract_board_type(pcb_code: str) -> str:
    upper_code = (pcb_code or "").upper()
    if any(marker.upper() in upper_code for marker in BANDAO_TYPE_MARKERS):
        return "半岛老化板"
    if "老化板" in upper_code or "HAST" in upper_code:
        return "老化板"
    if re.search(r"(?<![A-Z0-9])(?:ZP|FP)(?![A-Z0-9])", upper_code):
        return "老化板"
    return "应用板"


def extract_date_yyyymm(pcb_code: str, batch: str) -> str:
    match = re.search(r"(?:GC|6C)(\d{6})", pcb_code or "")
    if match:
        return match.group(1)
    match = re.search(r"(20\d{4})", batch or "")
    return match.group(1) if match else ""


def derive_layer_count(layer_count_text: str, production_model: str) -> int | None:
    if re.fullmatch(r"\d+(?:\.0+)?", layer_count_text or ""):
        return int(float(layer_count_text))
    match = re.match(r"(\d+)[A-Z]C", production_model or "", flags=re.IGNORECASE)
    if match:
        return int(match.group(1))
    if re.match(r"AC", production_model or "", flags=re.IGNORECASE):
        return 10
    return None


def clean_number(value: str) -> str:
    value = str(value or "").strip()
    if re.fullmatch(r"\d+\.0+", value):
        return value.split(".", 1)[0]
    return value


def parse_float(value: str) -> float | None:
    match = re.search(r"\d+(?:\.\d+)?", str(value or ""))
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def parse_measurement_um(value: str) -> float | None:
    text = str(value or "").strip()
    text = re.sub(r"^[≥＞>≤＜<≈~= ]+", "", text)
    text = re.sub(r"\s*(?:um|μm|微米)\s*$", "", text, flags=re.IGNORECASE)
    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def normalize_ounce_config(data: Any) -> dict[str, list[dict[str, Any]]]:
    if isinstance(data, list):
        data = {"outer_thresholds": data, "inner_thresholds": data}
    if not isinstance(data, dict):
        data = DEFAULT_OUNCE_CONFIG
    if "thresholds" in data:
        thresholds = data.get("thresholds") or DEFAULT_OUNCE_THRESHOLDS
        data = {"outer_thresholds": thresholds, "inner_thresholds": thresholds}
    outer = data.get("outer_thresholds") or DEFAULT_OUNCE_THRESHOLDS
    inner = data.get("inner_thresholds") or DEFAULT_OUNCE_THRESHOLDS
    reference = data.get("reference_thresholds")
    if not isinstance(reference, dict) or not all(reference.get(k) for k in ("outer_thresholds", "inner_thresholds")):
        reference = {"outer_thresholds": outer, "inner_thresholds": inner}
    return {"outer_thresholds": copy.deepcopy(outer), "inner_thresholds": copy.deepcopy(inner),
            "reference_thresholds": copy.deepcopy(reference)}


def ensure_ounce_config(output: Path = DEFAULT_OUTPUT) -> dict[str, list[dict[str, Any]]]:
    from library_store import lookup
    store = lookup(output / OUNCE_CONFIG_NAME)
    if store:
        data = store.get_state('ounce', DEFAULT_OUNCE_CONFIG)
        normalized = normalize_ounce_config(data)
        if data != normalized:
            store.set_state('ounce', normalized)
        return normalized
    path = output / OUNCE_CONFIG_NAME
    if not path.exists():
        normalized = normalize_ounce_config(DEFAULT_OUNCE_CONFIG)
        write_json(path, normalized)
        return normalized
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        normalized = normalize_ounce_config(data)
        if data != normalized:
            write_json(path, normalized)
        return normalized
    except Exception:
        return normalize_ounce_config(DEFAULT_OUNCE_CONFIG)


def thresholds_for_position(config: Any, metal_position: str) -> list[dict[str, Any]]:
    normalized = normalize_ounce_config(config)
    return normalized["outer_thresholds"] if metal_position == "外层" else normalized["inner_thresholds"]


def ounce_category(measured: str, layer_type: str, thresholds: Any = None, metal_position: str = "", unit: str = 'um') -> str:
    if layer_type != "metal":
        return ""
    from measurement_units import normalize,length_text
    if not normalize(unit):return ''
    value = parse_measurement_um(length_text(measured,unit,'um',storage=True))
    if value is None:
        return ""
    selected_thresholds = thresholds_for_position(thresholds or DEFAULT_OUNCE_CONFIG, metal_position)
    for item in selected_thresholds:
        min_um = item.get("min_um")
        max_um = item.get("max_um")
        if min_um is not None and value < float(min_um):
            continue
        if max_um is not None and value >= float(max_um):
            continue
        return str(item.get("label") or "")
    return ""


def copper_anomaly_status(measured: str, layer_type: str, metal_position: str, unit: str = 'um') -> str:
    if layer_type != "metal" or metal_position != "外层":
        return ""
    from measurement_units import normalize,length_text
    if not normalize(unit):return ''
    value = parse_measurement_um(length_text(measured,unit,'um',storage=True))
    if value is None:
        return ""
    return "异常" if value > 100 or value < 30 else "正常"


def apply_metal_position_and_ounce(rows: list[StackupRow], thresholds: Any = None) -> None:
    metal_indexes = [idx for idx, item in enumerate(rows) if item.layer_type == "metal"]
    explicit_outer = {
        idx
        for idx in metal_indexes
        if rows[idx].row_label.strip().lower() in {"top", "bom", "bottom"}
    }
    numeric = {idx:int(match[1]) for idx in metal_indexes
               if (match:=re.fullmatch(r'L(\d+)', rows[idx].row_label.strip(), re.I))}
    if not explicit_outer and numeric and len(numeric) == len(metal_indexes):
        edges = {min(numeric.values()), max(numeric.values())}
        outer_indexes = {idx for idx, number in numeric.items() if number in edges}
    else:
        outer_indexes = explicit_outer or ({metal_indexes[0], metal_indexes[-1]} if metal_indexes else set())
    for idx in metal_indexes:
        rows[idx].metal_position = "外层" if idx in outer_indexes else "内层"
        rows[idx].ounce_category = ounce_category(rows[idx].measured, rows[idx].layer_type, thresholds, rows[idx].metal_position, rows[idx].unit)
        rows[idx].anomaly_status = copper_anomaly_status(rows[idx].measured, rows[idx].layer_type, rows[idx].metal_position, rows[idx].unit)


def detect_resin_plug(rows_by_sheet: list[tuple[str, list[list[str]]]]) -> str:
    text = "\n".join(" ".join(cell for cell in row if cell) for _sheet, rows in rows_by_sheet for row in rows)
    return "树脂塞孔" if any(keyword in text for keyword in RESIN_KEYWORDS) else "非树脂塞孔"


def normalize_comparator(value: str) -> str:
    value = value.strip()
    if value in {"＞", ">", "≥", ">="}:
        return "≥"
    if value in {"＜", "<", "≤", "<="}:
        return "≤"
    return value


def stackup_preview(rows: list[StackupRow]) -> str:
    parts = []
    for item in rows[:16]:
        value = item.requirement
        if item.measured:
            value = f"{value}/{item.measured}" if value else item.measured
        parts.append(f"{item.row_label} {value}{item.unit}".strip())
    return "；".join(part for part in parts if part)


def extract_stackup(rows_by_sheet: list[tuple[str, list[list[str]]]]) -> list[StackupRow]:
    from report_stack_parser import parse_stack
    structured = parse_stack(rows_by_sheet)
    if structured:
        return structured
    result: list[StackupRow] = []
    for sheet_name, rows in rows_by_sheet:
        if "切片" not in sheet_name and not any("铜厚及介质层厚度测量" in " ".join(row) for row in rows):
            continue
        for ridx, row in enumerate(rows):
            text = " ".join(row)
            if "铜厚及介质层厚度测量" not in text:
                continue
            for data_row in rows[ridx + 3 : ridx + 18]:
                metal_label = data_row[0].strip() if len(data_row) > 0 else ""
                if metal_label and re.fullmatch(r"top|bom|L\d{1,2}", metal_label, flags=re.IGNORECASE):
                    requirement = ""
                    if len(data_row) > 3 and data_row[2]:
                        requirement = f"{normalize_comparator(data_row[2])}{clean_number(data_row[3])}".strip()
                    measured = clean_number(data_row[4]) if len(data_row) > 4 else ""
                    result.append(
                        StackupRow(
                            row_order=len(result) + 1,
                            source_page=0,
                            row_label=metal_label,
                            layer_type="metal",
                            comparator=normalize_comparator(data_row[2]) if len(data_row) > 2 else "",
                            requirement=requirement,
                            unit="um",
                            measured=measured,
                            ounce_category="",
                            anomaly_status="",
                            metal_position="",
                            status="",
                            source_line=f"{sheet_name} R{ridx + 1}: " + " | ".join(value for value in data_row if value),
                        )
                    )
                dielectric_label = data_row[5].strip() if len(data_row) > 5 else ""
                if dielectric_label and re.fullmatch(r"L\d{1,2}-L\d{1,2}", dielectric_label, flags=re.IGNORECASE):
                    requirement = clean_number(data_row[6]) if len(data_row) > 6 else ""
                    measured = clean_number(data_row[8]) if len(data_row) > 8 else ""
                    result.append(
                        StackupRow(
                            row_order=len(result) + 1,
                            source_page=0,
                            row_label=dielectric_label,
                            layer_type="dielectric",
                            comparator="",
                            requirement=requirement,
                            unit="um",
                            measured=measured,
                            ounce_category="",
                            anomaly_status="",
                            metal_position="",
                            status="",
                            source_line=f"{sheet_name} R{ridx + 1}: " + " | ".join(value for value in data_row if value),
                        )
                    )
            break
    return result


def parse_report_date(value):
    text=str(value or '').strip()
    match=re.search(r'((?:19|20)\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})',text)
    if not match and re.fullmatch(r'(?:19|20)\d{6}',text):match=re.match(r'(\d{4})(\d{2})(\d{2})',text)
    if match:
        try:
            value=datetime(*map(int,match.groups()))
            clock=re.match(r'\s*日?\s*[T\s]?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?',text[match.end():])
            if clock:
                value=value.replace(hour=int(clock[1]),minute=int(clock[2]),second=int(clock[3] or 0))
                return value.strftime('%Y-%m-%d %H:%M:%S' if clock[3] else '%Y-%m-%d %H:%M')
            return value.strftime('%Y-%m-%d')
        except ValueError:return ''
    if re.fullmatch(r'\d{5}(?:\.\d+)?',text) and 30000<=float(text)<=80000:
        date=datetime(1899,12,30)+timedelta(seconds=round(float(text)*86400))
        return date.strftime('%Y-%m-%d %H:%M:%S' if float(text)%1 else '%Y-%m-%d')
    return ''


def extract_report_dates(rows_by_sheet):
    labels=('报告出具时间','报告出具日期','出具时间','出具日期','签发时间','签发日期','报告日期','报告时间','发行日期')
    evidence=[]
    for sheet,rows in rows_by_sheet:
        for index,row in enumerate(rows):
            for col,text in enumerate(row):
                text=re.sub(r'\s+','',str(text))
                rank=next((i for i,label in enumerate(labels) if label in text),None)
                reference='批准' in text or '审核' in text
                if rank is None and not reference:continue
                values=list(row[col:col+10])
                if reference and index+1<len(rows):values+=rows[index+1][col:col+10]
                dates=sorted({v for cell in values if (v:=parse_report_date(cell))})
                for date in dates:evidence.append(dict(date=date,rank=rank if rank is not None else 100,source=f'{sheet} R{index+1}',kind=labels[rank] if rank is not None else '批准/审核日期（参考）'))
    exact=[e for e in evidence if e['rank']<100]
    best=min((e['rank'] for e in exact),default=100)
    dates={e['date'] for e in exact if e['rank']==best}
    refs={e['date'] for e in evidence if e['rank']==100}
    return dict(report_issue_date=next(iter(dates)) if len(dates)==1 else '',
                report_reference_date=next(iter(refs)) if len(refs)==1 else '',
                report_date_note='同优先级出具日期冲突' if len(dates)>1 else '报告明确标注' if len(dates)==1 else '未识别出具时间；批准/审核日期仅供参考',report_date_evidence=evidence)


def read_report_dates(path):
    with zipfile.ZipFile(path) as archive:
        shared=read_shared_strings(archive)
        return extract_report_dates([(name,read_sheet_rows(archive,target,shared)) for name,target in read_sheet_map(archive)])


def read_workbook(path: Path) -> tuple[dict[str, str], list[StackupRow], str]:
    with zipfile.ZipFile(path) as zf:
        shared = read_shared_strings(zf)
        sheets = read_sheet_map(zf)
        rows_by_sheet = [(name, read_sheet_rows(zf, target, shared, max_rows=1_048_576)) for name, target in sheets]
        stackup = extract_stackup(rows_by_sheet)
        for name, target in sheets:
            located = {item.source_cell: item for item in stackup if item.sheet == name and item.source_cell}
            if not located:
                continue
            root = ET.fromstring(zf.read(target))
            for cell in root.findall('.//a:sheetData/a:row/a:c', NS):
                item = located.get(cell.attrib.get('r'))
                if item is None:
                    continue
                formula, cached = cell.find('a:f', NS), cell.find('a:v', NS)
                item.formula = formula.text or '' if formula is not None else ''
                item.raw_value = cached.text if cached is not None else None
                if cell.attrib.get('t') == 'e':
                    item.measured = ''; item.diagnostic = 'excel_error'
                elif formula is not None and cached is None:
                    item.measured = ''; item.diagnostic = 'formula_without_cache'
    values = extract_key_values(rows_by_sheet)
    values["manufacturer"] = extract_manufacturer(rows_by_sheet)
    values.update(extract_report_dates(rows_by_sheet))
    resin_category = detect_resin_plug(rows_by_sheet)
    return values, stackup, resin_category


def group_key(values: dict[str, str], path: Path) -> str:
    parts = [
        values.get("production_model", ""),
        values.get("production_batch", ""),
        values.get("pcb_code", ""),
    ]
    joined = "|".join(parts).strip("|")
    if joined:
        return joined
    stem = re.sub(r"^\.", "", path.stem)
    return stem.split("+", 1)[0]


def file_fingerprint(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_rows(source: Path, thresholds: list[dict[str, Any]] | None = None) -> list[ReportRow]:
    groups: dict[str, dict[str, Any]] = {}
    thresholds = thresholds or DEFAULT_OUNCE_THRESHOLDS
    seen_files: dict[str, Path] = {}
    for path in sorted(source.rglob("*.xlsx")):
        if path.name.startswith(".") or path.name.startswith("~$"):
            continue
        try:
            fingerprint = file_fingerprint(path)
        except Exception:
            fingerprint = ""
        if fingerprint and fingerprint in seen_files:
            continue
        if fingerprint:
            seen_files[fingerprint] = path
        try:
            values, stackup, resin_category = read_workbook(path)
        except Exception as exc:
            key = f"failed|{path}"
            groups[key] = {"values": {}, "stackup": [], "files": [path], "warnings": [f"读取失败: {exc}"], "resin": ""}
            continue
        key = group_key(values, path)
        group = groups.setdefault(key, {"values": {}, "stackup": [], "files": [], "warnings": [], "resin": ""})
        group["files"].append(path)
        try:
            measurements = extract_measurements(path, path.relative_to(source).as_posix())
            for name, tables in measurements.items():
                group.setdefault(name, []).extend(tables)
        except Exception as exc:
            group["warnings"].append(f"测量提取失败 {path.name}: {exc}")
        for field_name, value in values.items():
            if value and not group["values"].get(field_name):
                group["values"][field_name] = value
        if stackup and len(stackup) > len(group["stackup"]):
            group["stackup"] = stackup
        if resin_category == "树脂塞孔" or not group.get("resin"):
            group["resin"] = resin_category

    rows: list[ReportRow] = []
    for key, group in groups.items():
        values = group["values"]
        files = sorted(group["files"])
        primary = files[0] if files else source
        pcb_code = values.get("pcb_code", "")
        production_model = values.get("production_model", "")
        production_batch = values.get("production_batch", "")
        project_name = extract_project_name(pcb_code, production_model)
        pcb_type = extract_board_type(pcb_code)
        date_yyyymm = extract_date_yyyymm(pcb_code, production_batch)
        layer_count_text = values.get("layer_count", "")
        layer_count = derive_layer_count(layer_count_text, production_model)
        if any(item.source_cell for item in group['stackup']):
            from report_stack_parser import layer_evidence
            layer_count, findings, _ = layer_evidence(group['stackup'], layer_count)
            group['warnings'].extend(findings)
        layer_category = f"{layer_count}层板" if layer_count and layer_count >= 2 else ""
        stackup = group["stackup"]
        apply_metal_position_and_ounce(stackup, thresholds)
        row_id = hashlib.sha1(key.encode("utf-8", errors="ignore")).hexdigest()[:12]
        warnings = list(group.get("warnings", []))
        if not pcb_code:
            warnings.append("未识别到客户型号")
        if not production_model:
            warnings.append("未识别到生产型号")
        if not layer_category:
            warnings.append("未识别到有效层数")
        rows.append(
            ReportRow(
                row_id=row_id,
                source_pdf=str(primary),
                relative_path=str(primary.relative_to(source)) if primary != source else "",
                document_dir=str(primary.parent),
                review_md=str(primary),
                pcb_code=pcb_code,
                pcb_code_raw=pcb_code,
                sn_code=extract_sn_code(pcb_code, production_model, *[p.stem for p in files]),
                project_name=project_name,
                pcb_type=pcb_type,
                date_yyyymm=date_yyyymm,
                board_confidence=1.0 if pcb_code else 0.0,
                metal_layer_count=layer_count,
                layer_count_category=layer_category,
                stack_summary=stackup_preview(stackup),
                stack_original_text="\n".join(item.source_line for item in stackup),
                stackup_preview=stackup_preview(stackup),
                stack_items=[],
                stackup_table=stackup,
                needs_review=bool(warnings),
                warnings=warnings,
                source_files=[str(item) for item in files],
                production_model=production_model,
                production_batch=production_batch,
                delivery_quantity=values.get("delivery_quantity", ""),
                resin_plug_category=group.get("resin") or "非树脂塞孔",
                manufacturer=values.get("manufacturer", ""),
                hole_copper_tables=group.get("hole_copper_tables", []),
                solder_mask_tables=group.get("solder_mask_tables", []),
            )
        )
    return sorted(rows, key=lambda row: (row.project_name, row.production_model, row.production_batch))


def write_dataset_csv(path: Path, rows: list[ReportRow]) -> None:
    columns = ["PCB编码", "SN", "项目名称", "PCB板类型", "日期", "层数类别", "树脂塞孔分类", "厂家", "生产型号", "生产批号", "交货/批次数量", "PCB叠层表预览", "来源文件", "提醒"]
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "PCB编码": row.pcb_code,
                    "SN": row.sn_code,
                    "项目名称": row.project_name,
                    "PCB板类型": row.pcb_type,
                    "日期": row.date_yyyymm,
                    "层数类别": row.layer_count_category,
                    "树脂塞孔分类": row.resin_plug_category,
                    "厂家": row.manufacturer,
                    "生产型号": row.production_model,
                    "生产批号": row.production_batch,
                    "交货/批次数量": row.delivery_quantity,
                    "PCB叠层表预览": row.stackup_preview,
                    "来源文件": row.source_pdf,
                    "提醒": "；".join(row.warnings),
                }
            )


def write_stackup_csv(path: Path, rows: list[ReportRow]) -> None:
    columns = ["PCB编码", "项目名称", "厂家", "生产型号", "生产批号", "层数类别", "树脂塞孔分类", "行名称", "类型", "内外层", "比较符", "要求厚度", "单位", "实测值", "盎司分类", "异常与否", "来源行", "备注", "来源文件"]
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            for item in row.stackup_table:
                writer.writerow(
                    {
                        "PCB编码": row.pcb_code,
                        "项目名称": row.project_name,
                        "厂家": row.manufacturer,
                        "生产型号": row.production_model,
                        "生产批号": row.production_batch,
                        "层数类别": row.layer_count_category,
                        "树脂塞孔分类": row.resin_plug_category,
                        "行名称": item.row_label,
                        "类型": item.layer_type,
                        "内外层": item.metal_position,
                        "比较符": item.comparator,
                        "要求厚度": item.requirement,
                        "单位": item.unit,
                        "实测值": item.measured,
                        "盎司分类": item.ounce_category,
                        "异常与否": item.anomaly_status,
                        "来源行": item.source_line,
                        "备注": item.remark,
                        "来源文件": row.source_pdf,
                    }
                )


def write_tree(path: Path, rows: list[ReportRow]) -> None:
    projects: dict[str, dict[str, Any]] = {}
    for row in rows:
        project = projects.setdefault(row.project_name or "", {"project_name": row.project_name or "", "boards": []})
        project["boards"].append(asdict(row))
    write_json(path, {"generated_at": now_iso(), "projects": list(projects.values())})


def write_measurement_csv(path: Path, rows: list[ReportRow], field_name: str) -> None:
    fields = ["PCB编码", "项目名称", "厂家", "测试点", "孔类别", "测量子列", "要求", "实测值", "单位", "原始判定", "汇总行", "来源文件", "Sheet", "单元格", "公式", "诊断"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for report in rows:
            for table in getattr(report, field_name):
                for item in table["rows"]:
                    for col in table["columns"]:
                        info = item["values"].get(col["key"], {})
                        writer.writerow([report.pcb_code, report.project_name, report.manufacturer, item["point"], col.get("hole_type", ""),
                                         col.get("measurement_column", "实测结果"), item["requirement"], info.get("value", ""), item["unit"],
                                         item["status"], item["is_summary"], table["source_file"], table["sheet"], info.get("cell", ""),
                                         info.get("formula", ""), info.get("diagnostic", "")])


def clear_previous_outputs(output: Path) -> None:
    for name in [
        "pcb_report_dataset.json",
        "pcb_report_dataset.csv",
        "pcb_report_stackup_tables.csv",
        "pcb_report_stack_items.csv",
        "pcb_report_tree.json",
        "index.html",
    ]:
        path = output / name
        if path.exists():
            path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description="Build PCB report dataset from Excel source files")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    thresholds = ensure_ounce_config(args.output)
    clear_previous_outputs(args.output)
    rows = build_rows(args.source, thresholds)
    write_json(
        args.output / "pcb_report_dataset.json",
        {
            "generated_at": now_iso(),
            "mode": "excel",
            "schema_version": SCHEMA_VERSION,
            "source_root": str(args.source),
            "processed_documents": len(rows),
            "rows": [asdict(row) for row in rows],
        },
    )
    write_dataset_csv(args.output / "pcb_report_dataset.csv", rows)
    write_stackup_csv(args.output / "pcb_report_stackup_tables.csv", rows)
    write_measurement_csv(args.output / "pcb_hole_copper_tables.csv", rows, "hole_copper_tables")
    write_measurement_csv(args.output / "pcb_solder_mask_tables.csv", rows, "solder_mask_tables")
    write_tree(args.output / "pcb_report_tree.json", rows)
    write_json(
        args.output / "excel_extract_summary.json",
        {
            "generated_at": now_iso(),
            "rows": len(rows),
            "with_stackup_table": sum(1 for row in rows if row.stackup_table),
            "stackup_rows": sum(len(row.stackup_table) for row in rows),
            "hole_copper_tables": sum(len(row.hole_copper_tables) for row in rows),
            "solder_mask_tables": sum(len(row.solder_mask_tables) for row in rows),
            "with_layer_category": sum(1 for row in rows if row.layer_count_category),
            "with_resin_plug": sum(1 for row in rows if row.resin_plug_category == "树脂塞孔"),
            "needs_review": sum(1 for row in rows if row.needs_review),
        },
    )
    print(json.dumps(json.loads((args.output / "excel_extract_summary.json").read_text(encoding="utf-8")), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
