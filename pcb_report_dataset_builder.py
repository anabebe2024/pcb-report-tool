#!/usr/bin/env python
"""
Build a reviewable PCB report dataset and an offline HTML table UI.

This script consumes the MD audit layer generated earlier. It does not OCR
PDFs again. It extracts first-pass fields from page_text/*.txt, writes CSV/JSON,
updates each document_review.md with an extracted-field audit block, and creates
a standalone local HTML table with project filtering.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


DEFAULT_AUDIT_ROOT = Path(r"E:\AI_TaskAndDemo\PCB数据整理\提取结果_MD审查版")
DEFAULT_OUTPUT = Path(r"E:\AI_TaskAndDemo\PCB数据整理\数据处理工具")

START_MARKER = "<!-- PCB_DATASET_EXTRACT_START -->"
END_MARKER = "<!-- PCB_DATASET_EXTRACT_END -->"

TYPE_WORDS = ["评估板", "测试板", "试验板", "验证板", "老化板", "转接板", "载板", "母板", "子板", "Evalboard"]
STACK_KEYWORDS = [
    "附页",
    "介质",
    "内外层",
    "导线厚度",
    "层导线",
    "铜厚",
    "厚度",
    "铜箔",
    "芯板",
    "基材",
    "绝缘",
    "L1",
    "L2",
    "L3",
    "L4",
    "外层",
    "内层",
]
NEGATIVE_STACK_KEYWORDS = [
    "绝缘电阻",
    "连通性",
    "短路",
    "开路",
    "阻抗",
    "孔中心",
    "边距离",
    "弓曲",
    "扭曲",
    "试验日期",
    "客户代号",
    "交货数量",
]


@dataclass
class StackItem:
    page_no: int
    layer_name: str
    layer_kind: str
    thickness: str
    unit: str
    raw_line: str
    confidence: float
    needs_review: bool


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
    status: str
    source_line: str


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
    stack_items: list[StackItem] = field(default_factory=list)
    stackup_table: list[StackupRow] = field(default_factory=list)
    needs_review: bool = True
    warnings: list[str] = field(default_factory=list)
    locked_fields: list[str] = field(default_factory=list)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def clean_line(line: str) -> str:
    line = line.replace("\u3000", " ")
    line = re.sub(r"[|]+", " | ", line)
    line = re.sub(r"\s+", " ", line)
    return line.strip()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize_board_candidate(text: str) -> str:
    value = clean_line(text)
    value = value.replace("—", "-").replace("－", "-").replace("一", "-")
    value = re.sub(r"\s+", "", value)
    value = value.replace("（", "(").replace("）", ")")
    value = value.strip(" ,;；:：|")
    # OCR often reads GC as 6C at the beginning; normalize only this prefix.
    value = re.sub(r"^6C(?=\d{6})", "GC", value)
    return value


def candidate_score(value: str, source_line: str) -> float:
    score = 0.0
    if re.search(r"GC\d{6}", value):
        score += 0.35
    if any(word in value for word in TYPE_WORDS):
        score += 0.25
    if "板名" in source_line:
        score += 0.05
    if re.search(r"\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}", source_line):
        score += 0.18
    if re.search(r"[A-Z]{2,}\d{3,}[A-Z0-9]*", value):
        score += 0.12
    if len(value) >= 18:
        score += 0.08
    return min(score, 1.0)


def extract_board_candidates(page_lines: list[tuple[int, str]]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    pattern = re.compile(
        r"((?:GC|6C)\d{6}[-\w]+(?:评估板|测试板|试验板|验证板|老化板|转接板|载板|母板|子板|Evalboard|板)?(?:[-\w]*)?)",
        re.IGNORECASE,
    )
    for page_no, raw in page_lines:
        line = clean_line(raw)
        matches = list(pattern.finditer(line))
        if "板名" in line and not matches:
            tail = re.split(r"板名", line, maxsplit=1)[-1]
            tail = re.split(r"试验日期|日期|检验项目|序号", tail, maxsplit=1)[0]
            matches = list(pattern.finditer(tail))
        for match in matches:
            raw_value = match.group(1)
            value = normalize_board_candidate(raw_value)
            if len(value) < 10:
                continue
            candidates.append(
                {
                    "page_no": page_no,
                    "raw": raw_value,
                    "value": value,
                    "source_line": line,
                    "confidence": candidate_score(value, line),
                }
            )
    candidates.sort(key=lambda item: (item["confidence"], len(item["value"])), reverse=True)
    return candidates


def extract_project_name(pcb_code: str) -> str:
    if not pcb_code:
        return ""
    value = pcb_code
    for word in TYPE_WORDS:
        value = value.replace(word, f"-{word}-")
    parts = [part for part in re.split(r"[-_/\\\s]+", value) if part]
    type_index = next((idx for idx, part in enumerate(parts) if any(word in part for word in TYPE_WORDS)), None)
    search_parts = parts[:type_index] if type_index is not None else parts
    project_like = []
    for part in search_parts:
        if re.fullmatch(r"(?:GC|6C)?\d{6}", part):
            continue
        if part in {"GC", "6C"}:
            continue
        part = re.sub(r"^(GC|6C)\d{6}$", "", part)
        if re.fullmatch(r"[A-Z]{2,}\d{2,}[A-Z0-9]*", part):
            project_like.append(part)
    if project_like:
        return project_like[-1]
    matches = [m.group(1) for m in re.finditer(r"([A-Z]{2,}\d{3,}[A-Z0-9]*)", pcb_code)]
    matches = [value for value in matches if not re.fullmatch(r"(?:GC|6C)?\d{6}", value)]
    return matches[-1] if matches else ""


def extract_board_type(pcb_code: str) -> str:
    if re.search(r"evalboard", pcb_code, re.IGNORECASE):
        return "评估板"
    for word in TYPE_WORDS:
        if word in pcb_code:
            if word == "Evalboard":
                return "评估板"
            return word
    return ""


def extract_date_yyyymm(pcb_code: str) -> str:
    match = re.search(r"(?:GC|6C)(\d{6})", pcb_code)
    return match.group(1) if match else ""


def classify_stack_line(line: str) -> tuple[str, str, float, bool]:
    layer_name = ""
    kind = "unknown"
    confidence = 0.35
    needs_review = True

    lmatch = re.search(r"\bL\s*([1-9]\d?)\b", line, re.IGNORECASE)
    if lmatch:
        layer_name = f"L{lmatch.group(1)}"
        kind = "metal"
        confidence += 0.25
        needs_review = False
    elif re.search(r"外层|内层|导线|铜厚|铜箔|孔壁铜|镀层", line):
        kind = "metal"
        confidence += 0.2
    elif re.search(r"介质|PP|芯板|基材|绝缘", line, re.IGNORECASE):
        kind = "dielectric"
        confidence += 0.2

    if not layer_name:
        if "外层" in line:
            layer_name = "外层"
        elif "内层" in line:
            layer_name = "内层"
        elif "介质" in line:
            layer_name = "介质"
        elif "芯板" in line:
            layer_name = "芯板"
        elif "基材" in line:
            layer_name = "基材"
        elif "厚度" in line:
            layer_name = "厚度项"

    return layer_name, kind, min(confidence, 1.0), needs_review


def extract_stack_items(page_lines: list[tuple[int, str]]) -> list[StackItem]:
    items: list[StackItem] = []
    seen: set[tuple[int, str]] = set()
    for idx, (page_no, raw) in enumerate(page_lines):
        line = clean_line(raw)
        if not line:
            continue
        if not any(keyword.lower() in line.lower() for keyword in STACK_KEYWORDS):
            continue
        if any(keyword.lower() in line.lower() for keyword in NEGATIVE_STACK_KEYWORDS):
            continue

        context_lines = [line]
        for look_ahead in (1, 2):
            if idx + look_ahead < len(page_lines) and page_lines[idx + look_ahead][0] == page_no:
                nxt = clean_line(page_lines[idx + look_ahead][1])
                if nxt and len(nxt) < 120:
                    context_lines.append(nxt)
        context = " / ".join(context_lines)
        if any(keyword.lower() in context.lower() for keyword in NEGATIVE_STACK_KEYWORDS):
            continue
        layer_name, layer_kind, base_conf, needs_review = classify_stack_line(context)
        nums = re.findall(r"(?<!\d)(\d+(?:\.\d+)?)\s*(um|μm|mm|mil)?", context, flags=re.IGNORECASE)
        if nums:
            for number, unit in nums[:4]:
                unit = unit or infer_unit(context)
                if not unit and layer_kind == "unknown":
                    continue
                if not unit and layer_kind == "dielectric":
                    continue
                key = (page_no, layer_name + number + unit + context[:60])
                if key in seen:
                    continue
                seen.add(key)
                confidence = base_conf + (0.15 if unit else 0.0)
                items.append(
                    StackItem(
                        page_no=page_no,
                        layer_name=layer_name or "待确认",
                        layer_kind=layer_kind,
                        thickness=number,
                        unit=unit,
                        raw_line=context,
                        confidence=round(min(confidence, 1.0), 2),
                        needs_review=needs_review or layer_kind == "unknown",
                    )
                )
        else:
            key = (page_no, context[:80])
            if key not in seen:
                seen.add(key)
                items.append(
                    StackItem(
                        page_no=page_no,
                        layer_name=layer_name or "待确认",
                        layer_kind=layer_kind,
                        thickness="",
                        unit="",
                        raw_line=context,
                        confidence=round(base_conf, 2),
                        needs_review=True,
                    )
                )
    return items[:40]


def infer_unit(context: str) -> str:
    if re.search(r"um|μm|μ", context, re.IGNORECASE):
        return "um"
    if re.search(r"\bmm\b", context, re.IGNORECASE):
        return "mm"
    if re.search(r"\bmil\b", context, re.IGNORECASE):
        return "mil"
    return ""


def normalize_stack_unit(text: str) -> str:
    if re.search(r"μ\s*m|µ\s*m|um|u\s*m|wm|ym|pm|yn|fem|him", text, re.IGNORECASE):
        return "um"
    if re.search(r"\bmm\b", text, re.IGNORECASE):
        return "mm"
    if re.search(r"\bmil\b", text, re.IGNORECASE):
        return "mil"
    return ""


def normalize_comparator(text: str) -> str:
    if "≥" in text or ">=" in text or re.search(r"\bz\s*=", text, re.IGNORECASE) or "之" in text:
        return "≥"
    if ">" in text:
        return "≥"
    if "≤" in text or "<=" in text:
        return "≤"
    if "=" in text:
        return "="
    return ""


def normalize_layer_label(raw: str) -> tuple[str, str]:
    value = raw.strip()
    value = value.replace("〈", "(").replace("（", "(").replace(")", "层)").replace("）", "层)")
    lmatch = re.search(r"[LCI]\s*([1-9]\d?)", value, re.IGNORECASE)
    if lmatch:
        layer_no = int(lmatch.group(1))
        if 1 <= layer_no <= 12:
            return f"L{layer_no}", "metal"
        return "", ""
    letter = re.fullmatch(r"[A-H]", value.strip(), flags=re.IGNORECASE)
    if letter:
        return letter.group(0).upper(), "dielectric"
    if re.search(r"介质|芯板|基材|PP|绝缘", value, re.IGNORECASE):
        return value, "dielectric"
    return "", ""


def extract_stackup_table(page_lines: list[tuple[int, str]]) -> list[StackupRow]:
    rows: list[StackupRow] = []
    seen: set[tuple[int, str, str, str]] = set()
    pages: dict[int, list[str]] = {}
    for page_no, raw in page_lines:
        if raw.strip():
            pages.setdefault(page_no, []).append(raw.rstrip())

    for page_no, lines in pages.items():
        strong_hits = [
            idx
            for idx, line in enumerate(lines)
            if re.search(r"内外层导|导线厚度|铜厚", line)
            and not any(keyword.lower() in line.lower() for keyword in NEGATIVE_STACK_KEYWORDS)
        ]
        page_hits = strong_hits or [
            idx
            for idx, line in enumerate(lines)
            if re.search(r"\(?\s*[Ll][1-9]\s*层?\)?", line)
            and not any(keyword.lower() in line.lower() for keyword in NEGATIVE_STACK_KEYWORDS)
        ]
        if not page_hits:
            continue
        start = max(0, min(page_hits) - 6)
        end = min(len(lines), max(page_hits) + 18)
        for line in lines[start:end]:
            cleaned = clean_line(line)
            if not cleaned:
                continue
            unit = normalize_stack_unit(cleaned)
            comparator = normalize_comparator(cleaned)
            label = ""
            layer_type = ""
            for token in re.findall(r"\(?\s*[LCI]\s*[1-9]\d?\s*层?\s*\)?|(?<![A-Z0-9])[A-G](?![A-Z0-9])|介质|芯板|基材", cleaned, flags=re.IGNORECASE):
                label, layer_type = normalize_layer_label(token)
                if label:
                    break
            if not label:
                continue
            if layer_type == "dielectric" and not unit:
                continue
            if layer_type == "metal" and not unit and not comparator:
                continue

            numbers = re.findall(r"(?<!\d)(\d+(?:\.\d+)?)", cleaned)
            useful_numbers: list[str] = []
            for value in numbers:
                if value == str(page_no) or value == "11":
                    continue
                if layer_type == "metal" and value == re.sub(r"\D", "", label):
                    continue
                useful_numbers.append(value)
            requirement = useful_numbers[0] if useful_numbers else ""
            measured = useful_numbers[1] if len(useful_numbers) > 1 else ""
            if not requirement and not measured:
                continue
            status = "合格" if "合格" in cleaned else ""
            key = (page_no, label, requirement, measured)
            if key in seen:
                continue
            seen.add(key)
            rows.append(
                StackupRow(
                    row_order=len(rows) + 1,
                    source_page=page_no,
                    row_label=label,
                    layer_type=layer_type,
                    comparator=comparator,
                    requirement=requirement,
                    unit=unit,
                    measured=measured,
                    status=status,
                    source_line=cleaned,
                )
            )
    return rows[:80]


def stackup_preview(rows: list[StackupRow]) -> str:
    if not rows:
        return ""
    parts = []
    for item in rows[:12]:
        value = item.requirement
        if item.measured:
            value = f"{value}/{item.measured}" if value else item.measured
        suffix = item.unit
        parts.append(f"{item.row_label} {value}{suffix}".strip())
    return "；".join(parts)


def derive_layer_count_from_stackup(table: list[StackupRow]) -> tuple[int | None, str]:
    l_numbers = set()
    for item in table:
        if item.layer_type != "metal":
            continue
        match = re.fullmatch(r"L([1-9]\d?)", item.row_label)
        if match:
            number = int(match.group(1))
            if number <= 12:
                l_numbers.add(number)
    if not l_numbers:
        return None, ""
    count = max(l_numbers)
    if count < 2 or count % 2 != 0:
        return None, ""
    if l_numbers != set(range(1, count + 1)):
        return None, ""
    return count, f"{count}层板"


def derive_layer_count(items: list[StackItem]) -> tuple[int | None, str]:
    l_numbers = set()
    for item in items:
        match = re.fullmatch(r"L([1-9]\d?)", item.layer_name)
        if match:
            l_numbers.add(int(match.group(1)))
        for raw_match in re.finditer(r"\bL\s*([1-9]\d?)\b", item.raw_line, flags=re.IGNORECASE):
            l_numbers.add(int(raw_match.group(1)))
    if not l_numbers:
        return None, ""
    count = max(l_numbers)
    expected = set(range(1, count + 1))
    if l_numbers != expected:
        return None, ""
    if count < 2 or count % 2 != 0:
        return None, ""
    return count, f"{count}层板"


def stack_summary(items: list[StackItem]) -> str:
    parts = []
    for item in items[:6]:
        value = f"{item.layer_name}:{item.thickness}{item.unit}" if item.thickness else f"{item.layer_name}:待确认"
        parts.append(value)
    return "见叠层明细表" if parts else "未识别到可靠叠层明细"


def extract_stack_original_text(page_lines: list[tuple[int, str]]) -> str:
    pages: dict[int, list[str]] = {}
    for page_no, raw in page_lines:
        line = raw.rstrip()
        if line.strip():
            pages.setdefault(page_no, []).append(line)

    blocks: list[str] = []
    for page_no, lines in pages.items():
        hits = [
            idx
            for idx, line in enumerate(lines)
            if any(keyword.lower() in line.lower() for keyword in STACK_KEYWORDS)
            and not any(keyword.lower() in line.lower() for keyword in NEGATIVE_STACK_KEYWORDS)
        ]
        if not hits:
            continue
        start = max(0, min(hits) - 4)
        end = min(len(lines), max(hits) + 10)
        blocks.append("\n".join([f"[Page {page_no}]", *lines[start:end]]))
    return "\n\n".join(blocks[:8])


def collect_page_lines(document_dir: Path) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    for path in sorted((document_dir / "page_text").glob("page_*.txt")):
        match = re.search(r"page_(\d+)", path.stem)
        page_no = int(match.group(1)) if match else 0
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            lines.append((page_no, line))
    return lines


def audit_block(row: ReportRow) -> str:
    stack_lines = []
    for item in row.stackup_table[:30]:
        stack_lines.append(
            f"| {item.source_page} | {item.row_label} | {item.layer_type} | {item.comparator} | {item.requirement} | {item.unit} | {item.measured} | {item.status} | {item.source_line.replace('|', '/')} |"
        )
    if not stack_lines:
        stack_lines.append("|  |  |  |  |  |  |  |  | 未识别到叠层源表行 |")

    warnings = "；".join(row.warnings) if row.warnings else "无"
    return "\n".join(
        [
            START_MARKER,
            "",
            "## 已识别字段与叠层源表",
            "",
            f"- 生成时间: {now_iso()}",
            f"- PCB编码: `{row.pcb_code or '待确认'}`",
            f"- PCB编码原始OCR: `{row.pcb_code_raw or '待确认'}`",
            f"- 项目名称: `{row.project_name or '待确认'}`",
            f"- PCB板类型: `{row.pcb_type or ''}`",
            f"- 日期: `{row.date_yyyymm or '待确认'}`",
            f"- 层数类别: `{row.layer_count_category or ''}`",
            f"- 需要人工确认: `{'是' if row.needs_review else '否'}`",
            f"- 提醒: {warnings}",
            "",
            "| 页码 | 行名称 | 类型 | 比较符 | 要求厚度 | 单位 | 实测值 | 结果 | 原始OCR行 |",
            "|---|---|---|---|---|---|---|---|---|",
            *stack_lines,
            "",
            END_MARKER,
            "",
        ]
    )


def update_review_md(path: Path, row: ReportRow) -> None:
    if not path.exists():
        return
    content = path.read_text(encoding="utf-8", errors="replace")
    block = audit_block(row)
    if START_MARKER in content and END_MARKER in content:
        content = re.sub(
            re.escape(START_MARKER) + r".*?" + re.escape(END_MARKER) + r"\s*",
            lambda _match: block,
            content,
            flags=re.S,
        )
    else:
        content = content.rstrip() + "\n\n" + block
    path.write_text(content, encoding="utf-8")


def build_row(doc_meta: dict[str, Any]) -> ReportRow:
    document_dir = Path(doc_meta["output_dir"])
    page_lines = collect_page_lines(document_dir)
    candidates = extract_board_candidates(page_lines)
    best = candidates[0] if candidates else {}
    pcb_code = best.get("value", "")
    pcb_code_raw = best.get("raw", "")
    project = extract_project_name(pcb_code)
    pcb_type = extract_board_type(pcb_code)
    date = extract_date_yyyymm(pcb_code)
    stack_items = extract_stack_items(page_lines)
    stackup_table = extract_stackup_table(page_lines)
    stack_original_text = extract_stack_original_text(page_lines)
    metal_count, layer_category = derive_layer_count_from_stackup(stackup_table)
    if not layer_category:
        metal_count, layer_category = derive_layer_count(stack_items)
    warnings: list[str] = []
    if not pcb_code:
        warnings.append("未识别到PCB编码/板名")
    if not project:
        warnings.append("未识别到项目名称")
    if not date:
        warnings.append("未识别到GC日期")
    if not layer_category:
        warnings.append("层数类别待确认")
    if stackup_table and not any(re.fullmatch(r"L([1-9]\d?)", item.row_label) for item in stackup_table if item.layer_type == "metal"):
        warnings.append("未发现明确L1/L2等金属层证据，禁止自动判层")
    if pcb_code and best.get("confidence", 0) < 0.75:
        warnings.append("板名识别置信度较低")

    review_md = str(document_dir / "document_review.md")
    row = ReportRow(
        row_id=document_dir.name,
        source_pdf=doc_meta.get("source_path", ""),
        relative_path=doc_meta.get("relative_path", ""),
        document_dir=str(document_dir),
        review_md=review_md,
        pcb_code=pcb_code,
        pcb_code_raw=pcb_code_raw,
        project_name=project,
        pcb_type=pcb_type,
        date_yyyymm=date,
        board_confidence=round(float(best.get("confidence", 0.0)), 2),
        metal_layer_count=metal_count,
        layer_count_category=layer_category,
        stack_summary=stackup_preview(stackup_table) or stack_summary(stack_items),
        stack_original_text=stack_original_text,
        stackup_preview=stackup_preview(stackup_table),
        stack_items=stack_items,
        stackup_table=stackup_table,
        needs_review=bool(warnings or any(item.needs_review for item in stack_items)),
        warnings=warnings,
    )
    return row


EDITABLE_FIELDS = {
    "pcb_code",
    "project_name",
    "pcb_type",
    "date_yyyymm",
    "layer_count_category",
    "stack_original_text",
    "stackup_preview",
    "stackup_table",
}


def apply_user_overrides(rows: list[ReportRow], output_dir: Path) -> None:
    path = output_dir / "pcb_report_user_overrides.json"
    if not path.exists():
        return
    data = read_json(path)
    by_row = data.get("rows", {})
    for row in rows:
        saved = by_row.get(row.row_id) or {}
        values = saved.get("values", {})
        locked = set(saved.get("locked_fields", []))
        if "stackup_table" in locked and "stackup_table" in values:
            table = []
            for idx, item in enumerate(values["stackup_table"] or []):
                if isinstance(item, dict):
                    table.append(
                        StackupRow(
                            row_order=int(item.get("row_order") or idx + 1),
                            source_page=int(item.get("source_page") or 0),
                            row_label=str(item.get("row_label") or ""),
                            layer_type=str(item.get("layer_type") or ""),
                            comparator=str(item.get("comparator") or ""),
                            requirement=str(item.get("requirement") or ""),
                            unit=str(item.get("unit") or ""),
                            measured=str(item.get("measured") or ""),
                            status=str(item.get("status") or ""),
                            source_line=str(item.get("source_line") or ""),
                        )
                    )
            row.stackup_table = table
            row.stackup_preview = stackup_preview(table)
            row.metal_layer_count, row.layer_count_category = derive_layer_count_from_stackup(table)
        for field_name in EDITABLE_FIELDS - {"stackup_table"}:
            if field_name in locked and field_name in values:
                setattr(row, field_name, values[field_name])
        row.locked_fields = sorted(locked)


def write_csv_dataset(path: Path, rows: list[ReportRow]) -> None:
    columns = [
        "PCB编码",
        "项目名称",
        "PCB板类型",
        "日期",
        "层数类别",
        "PCB叠层表预览",
        "PCB叠层原文信息",
        "需复核",
        "板名置信度",
        "来源PDF",
        "审查MD",
        "提醒",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "PCB编码": row.pcb_code,
                    "项目名称": row.project_name,
                    "PCB板类型": row.pcb_type,
                    "日期": row.date_yyyymm,
                    "层数类别": row.layer_count_category,
                    "PCB叠层表预览": row.stackup_preview,
                    "PCB叠层原文信息": row.stack_original_text,
                    "需复核": "是" if row.needs_review else "否",
                    "板名置信度": row.board_confidence,
                    "来源PDF": row.source_pdf,
                    "审查MD": row.review_md,
                    "提醒": "；".join(row.warnings),
                }
            )


def write_stack_items_csv(path: Path, rows: list[ReportRow]) -> None:
    columns = [
        "项目名称",
        "PCB编码",
        "PCB板类型",
        "日期",
        "层数类别",
        "页码",
        "层名称",
        "层类别",
        "厚度",
        "单位",
        "置信度",
        "需复核",
        "原始OCR片段",
        "审查MD",
        "来源PDF",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            if not row.stack_items:
                writer.writerow(
                    {
                        "项目名称": row.project_name,
                        "PCB编码": row.pcb_code,
                        "PCB板类型": row.pcb_type,
                        "日期": row.date_yyyymm,
                        "层数类别": row.layer_count_category,
                        "需复核": "是",
                        "原始OCR片段": "未识别到叠层候选",
                        "审查MD": row.review_md,
                        "来源PDF": row.source_pdf,
                    }
                )
                continue
            for item in row.stack_items:
                writer.writerow(
                    {
                        "项目名称": row.project_name,
                        "PCB编码": row.pcb_code,
                        "PCB板类型": row.pcb_type,
                        "日期": row.date_yyyymm,
                        "层数类别": row.layer_count_category,
                        "页码": item.page_no,
                        "层名称": item.layer_name,
                        "层类别": item.layer_kind,
                        "厚度": item.thickness,
                        "单位": item.unit,
                        "置信度": item.confidence,
                        "需复核": "是" if item.needs_review else "否",
                        "原始OCR片段": item.raw_line,
                        "审查MD": row.review_md,
                        "来源PDF": row.source_pdf,
                    }
                )


def write_stackup_tables_csv(path: Path, rows: list[ReportRow]) -> None:
    columns = [
        "项目名称",
        "PCB编码",
        "PCB板类型",
        "日期",
        "层数类别",
        "页码",
        "行名称",
        "类型",
        "比较符",
        "要求厚度",
        "单位",
        "实测值",
        "结果",
        "原始OCR行",
        "审查MD",
        "来源PDF",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            if not row.stackup_table:
                writer.writerow(
                    {
                        "项目名称": row.project_name,
                        "PCB编码": row.pcb_code,
                        "PCB板类型": row.pcb_type,
                        "日期": row.date_yyyymm,
                        "层数类别": row.layer_count_category,
                        "原始OCR行": "未识别到叠层源表行",
                        "审查MD": row.review_md,
                        "来源PDF": row.source_pdf,
                    }
                )
                continue
            for item in row.stackup_table:
                writer.writerow(
                    {
                        "项目名称": row.project_name,
                        "PCB编码": row.pcb_code,
                        "PCB板类型": row.pcb_type,
                        "日期": row.date_yyyymm,
                        "层数类别": row.layer_count_category,
                        "页码": item.source_page,
                        "行名称": item.row_label,
                        "类型": item.layer_type,
                        "比较符": item.comparator,
                        "要求厚度": item.requirement,
                        "单位": item.unit,
                        "实测值": item.measured,
                        "结果": item.status,
                        "原始OCR行": item.source_line,
                        "审查MD": row.review_md,
                        "来源PDF": row.source_pdf,
                    }
                )


def build_tree(rows: list[ReportRow]) -> list[dict[str, Any]]:
    projects: dict[str, dict[str, Any]] = {}
    for row in rows:
        project_name = row.project_name or "待确认"
        project = projects.setdefault(project_name, {"project_name": project_name, "boards": []})
        project["boards"].append(
            {
                "pcb_code": row.pcb_code,
                "pcb_type": row.pcb_type,
                "date_yyyymm": row.date_yyyymm,
                "layer_count_category": row.layer_count_category,
                "needs_review": row.needs_review,
                "warnings": row.warnings,
                "review_md": row.review_md,
                "source_pdf": row.source_pdf,
                "stack_table": [asdict(item) for item in row.stackup_table],
                "stack_original_text": row.stack_original_text,
                "locked_fields": row.locked_fields,
            }
        )
    return [projects[key] for key in sorted(projects)]


def html_shell(rows: list[dict[str, Any]]) -> str:
    data = json.dumps(rows, ensure_ascii=False)
    data = data.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>PCB报告数据处理工具</title>
  <style>
    :root {{
      --bg: #f6f7f9;
      --panel: #ffffff;
      --line: #d7dce2;
      --text: #1d242d;
      --muted: #5f6b7a;
      --accent: #1264a3;
      --warn: #9a5b00;
    }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: "Microsoft YaHei", "Segoe UI", Arial, sans-serif; color: var(--text); background: var(--bg); }}
    .app {{ display: grid; grid-template-columns: 280px minmax(0, 1fr); min-height: 100vh; }}
    aside {{ border-right: 1px solid var(--line); background: var(--panel); padding: 14px; overflow: auto; }}
    main {{ min-width: 0; display: flex; flex-direction: column; }}
    .toolbar {{ display: flex; align-items: center; gap: 10px; padding: 12px 14px; border-bottom: 1px solid var(--line); background: var(--panel); }}
    .search {{ width: 280px; max-width: 40vw; padding: 8px 10px; border: 1px solid var(--line); border-radius: 6px; font-size: 14px; }}
    .btn {{ border: 1px solid var(--line); background: #fff; color: var(--text); padding: 8px 10px; border-radius: 6px; cursor: pointer; font-size: 14px; }}
    .btn.primary {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
    .count {{ color: var(--muted); margin-left: auto; white-space: nowrap; }}
    h1 {{ font-size: 18px; margin: 0 0 12px; }}
    h2 {{ font-size: 14px; margin: 18px 0 8px; }}
    .project-list {{ display: grid; gap: 6px; }}
    label.project {{ display: grid; grid-template-columns: 20px minmax(0, 1fr) auto; gap: 6px; align-items: center; font-size: 13px; }}
    .project span {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .badge {{ color: var(--muted); font-variant-numeric: tabular-nums; }}
    .table-wrap {{ overflow: auto; flex: 1; }}
    table {{ border-collapse: separate; border-spacing: 0; width: 100%; min-width: 1360px; background: #fff; }}
    th, td {{ border-right: 1px solid var(--line); border-bottom: 1px solid var(--line); padding: 8px 10px; vertical-align: top; font-size: 13px; line-height: 1.45; }}
    th {{ position: sticky; top: 0; z-index: 2; background: #eef2f6; text-align: left; font-weight: 700; }}
    tr.needs-review td:first-child {{ border-left: 3px solid var(--warn); }}
    .mono {{ font-family: Consolas, "Courier New", monospace; font-size: 12px; }}
    .stack {{ max-width: 360px; white-space: normal; }}
    .path {{ max-width: 260px; word-break: break-all; color: var(--muted); }}
    .empty {{ padding: 32px; color: var(--muted); }}
    @media (max-width: 900px) {{
      .app {{ grid-template-columns: 1fr; }}
      aside {{ max-height: 280px; border-right: 0; border-bottom: 1px solid var(--line); }}
      .toolbar {{ flex-wrap: wrap; }}
      .count {{ margin-left: 0; }}
    }}
  </style>
</head>
<body>
  <div class="app">
    <aside>
      <h1>PCB报告数据表</h1>
      <input id="projectSearch" class="search" style="width:100%;max-width:none" placeholder="搜索项目名称">
      <h2>项目名称</h2>
      <div id="projectList" class="project-list"></div>
    </aside>
    <main>
      <div class="toolbar">
        <input id="globalSearch" class="search" placeholder="搜索PCB编码、项目、类型、路径">
        <button id="showOnly" class="btn primary">只显示所选项目</button>
        <button id="hideSelected" class="btn">隐藏所选项目</button>
        <button id="resetFilters" class="btn">重置筛选</button>
        <span id="count" class="count"></span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>PCB编码</th>
              <th>项目名称</th>
              <th>PCB板类型</th>
              <th>日期</th>
              <th>叠层信息</th>
              <th>层数类别</th>
              <th>需复核</th>
              <th>来源</th>
            </tr>
          </thead>
          <tbody id="tbody"></tbody>
        </table>
        <div id="empty" class="empty" hidden>没有符合筛选条件的数据。</div>
      </div>
    </main>
  </div>
  <script id="dataset" type="application/json">{data}</script>
  <script>
    const rows = JSON.parse(document.getElementById('dataset').textContent);
    const state = {{ mode: 'all', selected: new Set(), query: '', projectQuery: '' }};
    const tbody = document.getElementById('tbody');
    const projectList = document.getElementById('projectList');
    const count = document.getElementById('count');
    const empty = document.getElementById('empty');
    const esc = (value) => String(value ?? '').replace(/[&<>"']/g, ch => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[ch]));
    const projectCounts = [...rows.reduce((map, row) => {{
      const key = row.project_name || '待确认';
      map.set(key, (map.get(key) || 0) + 1);
      return map;
    }}, new Map()).entries()].sort((a,b) => a[0].localeCompare(b[0], 'zh-CN'));

    function renderProjects() {{
      const q = state.projectQuery.trim().toLowerCase();
      projectList.innerHTML = projectCounts.filter(([name]) => !q || name.toLowerCase().includes(q)).map(([name, n]) => `
        <label class="project" title="${{esc(name)}}">
          <input type="checkbox" value="${{esc(name)}}" ${{state.selected.has(name) ? 'checked' : ''}}>
          <span>${{esc(name)}}</span>
          <em class="badge">${{n}}</em>
        </label>
      `).join('');
      projectList.querySelectorAll('input').forEach(input => {{
        input.addEventListener('change', () => {{
          if (input.checked) state.selected.add(input.value); else state.selected.delete(input.value);
          renderRows();
        }});
      }});
    }}

    function visibleRows() {{
      const q = state.query.trim().toLowerCase();
      return rows.filter(row => {{
        const project = row.project_name || '待确认';
        if (state.mode === 'only' && state.selected.size && !state.selected.has(project)) return false;
        if (state.mode === 'hide' && state.selected.has(project)) return false;
        if (!q) return true;
        return [row.pcb_code, row.project_name, row.pcb_type, row.date_yyyymm, row.layer_count_category, row.stack_summary, row.source_pdf, row.review_md]
          .some(value => String(value || '').toLowerCase().includes(q));
      }});
    }}

    function renderRows() {{
      const list = visibleRows();
      tbody.innerHTML = list.map(row => `
        <tr class="${{row.needs_review ? 'needs-review' : ''}}">
          <td class="mono">${{esc(row.pcb_code || '待确认')}}</td>
          <td>${{esc(row.project_name || '待确认')}}</td>
          <td>${{esc(row.pcb_type || '待确认')}}</td>
          <td class="mono">${{esc(row.date_yyyymm || '待确认')}}</td>
          <td class="stack">${{esc(row.stack_summary || '待确认')}}</td>
          <td>${{esc(row.layer_count_category || '待确认')}}</td>
          <td>${{row.needs_review ? '是' : '否'}}<br><span class="badge">${{esc((row.warnings || []).join('；'))}}</span></td>
          <td class="path">
            <strong>MD</strong><br><span class="mono">${{esc(row.review_md)}}</span><br>
            <strong>PDF</strong><br><span class="mono">${{esc(row.source_pdf)}}</span>
          </td>
        </tr>
      `).join('');
      empty.hidden = list.length !== 0;
      count.textContent = `显示 ${{list.length}} / ${{rows.length}}`;
    }}

    document.getElementById('projectSearch').addEventListener('input', event => {{
      state.projectQuery = event.target.value;
      renderProjects();
    }});
    document.getElementById('globalSearch').addEventListener('input', event => {{
      state.query = event.target.value;
      renderRows();
    }});
    document.getElementById('showOnly').addEventListener('click', () => {{ state.mode = 'only'; renderRows(); }});
    document.getElementById('hideSelected').addEventListener('click', () => {{ state.mode = 'hide'; renderRows(); }});
    document.getElementById('resetFilters').addEventListener('click', () => {{
      state.mode = 'all';
      state.selected.clear();
      state.query = '';
      state.projectQuery = '';
      document.getElementById('globalSearch').value = '';
      document.getElementById('projectSearch').value = '';
      renderProjects();
      renderRows();
    }});
    renderProjects();
    renderRows();
  </script>
</body>
</html>"""


def write_html(path: Path, rows: list[ReportRow]) -> None:
    public_rows = []
    for row in rows:
        data = asdict(row)
        data["stack_items"] = [asdict(item) for item in row.stack_items]
        public_rows.append(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_shell(public_rows), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build PCB report dataset and offline UI")
    parser.add_argument("--audit-root", type=Path, default=DEFAULT_AUDIT_ROOT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--mode", choices=["sample", "full"], default="sample")
    parser.add_argument("--sample-size", type=int, default=10)
    parser.add_argument("--sample-contains", default="2431006")
    args = parser.parse_args()

    index = read_json(args.audit_root / "index.json")
    docs = index["documents"]
    if args.mode == "sample":
        selected = docs[: args.sample_size]
        if args.sample_contains and not any(args.sample_contains in doc.get("source_path", "") for doc in selected):
            special = next((doc for doc in docs if args.sample_contains in doc.get("source_path", "")), None)
            if special:
                selected = selected[:-1] + [special]
    else:
        selected = docs

    rows = [build_row(doc) for doc in selected]
    rows.sort(key=lambda row: (row.project_name or "ZZZ", row.pcb_code or row.relative_path))

    output_dir = args.output
    apply_user_overrides(rows, output_dir)

    for row in rows:
        update_review_md(Path(row.review_md), row)

    write_json(
        output_dir / "pcb_report_dataset.json",
        {
            "generated_at": now_iso(),
            "mode": args.mode,
            "source_audit_root": str(args.audit_root),
            "total_source_documents": len(docs),
            "processed_documents": len(rows),
            "rows": [asdict(row) for row in rows],
        },
    )
    write_json(output_dir / "pcb_report_tree.json", {"generated_at": now_iso(), "projects": build_tree(rows)})
    write_csv_dataset(output_dir / "pcb_report_dataset.csv", rows)
    write_stack_items_csv(output_dir / "pcb_report_stack_items.csv", rows)
    write_stackup_tables_csv(output_dir / "pcb_report_stackup_tables.csv", rows)
    write_html(output_dir / "index.html", rows)
    summary = {
        "mode": args.mode,
        "processed_documents": len(rows),
        "needs_review": sum(1 for row in rows if row.needs_review),
        "identified_pcb_code": sum(1 for row in rows if row.pcb_code),
        "identified_project": sum(1 for row in rows if row.project_name),
        "identified_layer_category": sum(1 for row in rows if row.layer_count_category),
        "output": str(output_dir),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
