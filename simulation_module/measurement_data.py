"""Lossless section extraction for thickness measurements in OOXML workbooks."""
from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

IMAGE_KEYS = {'image_stack':'image_stack_tables', 'image_via':'image_via_tables'}
SCHEMA_VERSION = 2
KINDS = {"hole": "hole_copper_tables", "mask": "solder_mask_tables"}


def stable_id(*parts: object) -> str:
    return hashlib.sha256("\x1f".join(map(str, parts)).encode("utf-8")).hexdigest()[:24]


def column_name(index: int) -> str:
    result = ""
    while index:
        index, rest = divmod(index - 1, 26)
        result = chr(65 + rest) + result
    return result


def extract_measurements(path: Path, source_key: str) -> dict[str, list[dict]]:
    import excel_dataset_builder as b
    output = {key: [] for key in KINDS.values()}
    with zipfile.ZipFile(path) as archive:
        shared = b.read_shared_strings(archive)
        for sheet, target in b.read_sheet_map(archive):
            root = ET.fromstring(archive.read(target))
            cells, rows, spans = {}, {}, []
            for node in root.findall(".//a:sheetData/a:row/a:c", b.NS):
                ref = node.attrib["r"]
                col = b.col_to_index(ref)
                row = int(re.search(r"\d+", ref)[0])
                formula = node.find("a:f", b.NS)
                cached = node.find("a:v", b.NS)
                value = b.cell_value(node, shared)
                info = {"value": value, "formula": formula.text or "" if formula is not None else "",
                        "formula_attributes": dict(formula.attrib) if formula is not None else {},
                        "raw_value": cached.text if cached is not None else None,
                        "cell_type": node.attrib.get("t", ""), "cell": ref}
                cells[(row, col)] = info
                rows.setdefault(row, {})[col] = value
            for node in root.findall(".//a:mergeCell", b.NS):
                start, end = node.attrib["ref"].split(":")
                spans.append((int(re.search(r"\d+", start)[0]), b.col_to_index(start),
                              int(re.search(r"\d+", end)[0]), b.col_to_index(end)))

            def text_at(row: int) -> str:
                return " ".join(rows.get(row, {}).values())

            # A shipping-report aggregate is traceable data, not an invented sampling point.
            for r, values in rows.items():
                label_col = next((c for c, text in values.items() if re.sub(r'\s+', '', text) == '孔壁铜厚'), None)
                if label_col is None:
                    continue
                col = next((c for c, text in sorted(values.items()) if c > label_col and re.fullmatch(r'\d+(?:\.\d+)?(?:[eE][+-]?\d+)?', text)), None)
                if col is None:
                    continue
                from measurement_units import normalize
                unit = next((normalize(text) for c, text in sorted(values.items()) if c > col and normalize(text)), '')
                table_id = stable_id(source_key, sheet, 'hole_summary', r)
                key = f'c{col}'
                info = dict(cells[(r, col)])
                info['diagnostic'] = 'unknown_unit' if not unit else ''
                item = dict(item_id=stable_id(table_id, info['cell']), point='报告汇总', is_summary=True,
                            unit=unit, requirement='', status='', remark='报告汇总值，不作为逐测点统计样本',
                            values={key: info}, source_file=str(path), source_relative=source_key,
                            sheet=sheet, source_row=r, raw_cells={column_name(c): dict(cells[(r,c)]) for c in values})
                output['hole_copper_tables'].append(dict(table_id=table_id, kind='hole',
                    title='孔壁铜厚（报告汇总）', source_file=str(path), source_relative=source_key,
                    sheet=sheet, start_cell=f'{column_name(label_col)}{r}', merged_cells=[], rows=[item],
                    columns=[dict(key=key, label='报告汇总值', hole_type='报告汇总',
                                  measurement_column='汇总', excel_column=column_name(col))]))

            sections = []
            for r in sorted(rows):
                text = text_at(r).strip()
                kind = "hole" if re.search(r"孔铜厚(?:度)?的?测量", text) else "mask" if re.search(r"阻焊厚度测量", text) else None
                # A section title occupies the left side and is not a template note.
                left = next((v for c, v in sorted(rows[r].items()) if v), "")
                if kind and "测量点" not in left and re.match(r"^(?:\d+(?:\.\d+)*\s*)?(?:孔铜厚|阻焊厚度)", left):
                    sections.append((r, kind, text))
            for start, kind, title in sections:
                end = next((r for r in sorted(rows) if r > start and re.match(r"^\d+\.\d+\s+", text_at(r).strip())), max(rows, default=start) + 1)
                header = next((r for r in sorted(rows) if start < r < end and any("测试点" in v or "测量点" == v for v in rows[r].values())), None)
                if header is None:
                    continue
                table_id = stable_id(source_key, sheet, kind, f"A{start}")
                merges = [f"{column_name(c1)}{r1}:{column_name(c2)}{r2}" for r1,c1,r2,c2 in spans if start <= r1 < end]
                table = {"table_id": table_id, "kind": kind, "title": title, "source_file": str(path),
                         "source_relative": source_key, "sheet": sheet, "start_cell": f"A{start}",
                         "merged_cells": merges, "rows": [], "columns": []}
                unit = "mm" if re.search(r"单位\s*[:：]?\s*mm",title,re.I) else "um"
                h = rows[header]
                point_col = next(c for c,v in h.items() if "测试点" in v or "测量点" == v)
                if kind == "hole":
                    groups = [(c,v) for c,v in sorted(h.items()) if c > point_col and v.strip()]
                    for n,(col,label) in enumerate(groups):
                        stop = groups[n+1][0] if n+1 < len(groups) else max((c2+1 for r1,c1,r2,c2 in spans if r1 == header and c1 == col), default=col+1)
                        anchors = set()
                        for r in range(header+1, end):
                            point = rows.get(r,{}).get(point_col, "").strip()
                            if not re.fullmatch(r"[A-Za-z]\d*|Max\.?|Min\.?|Avg\.?|最大值?|最小值?|平均值?", point, re.I):
                                continue
                            for c in range(col,stop):
                                merged_child = any(r1<=r<=r2 and c1<=c<=c2 and (r,c)!=(r1,c1) for r1,c1,r2,c2 in spans)
                                if not merged_child:
                                    anchors.add(c)
                        for i,c in enumerate(sorted(anchors) or [col],1):
                            table["columns"].append({"key":f"c{c}", "label":f"{label} 测量{i}", "hole_type":label,
                                                     "measurement_column":f"测量{i}", "excel_column":column_name(c)})
                else:
                    requirement_col = next((c for c,v in h.items() if "要求" in v), None)
                    measured_col = next((c for c,v in h.items() if "实测" in v), None)
                    status_col = next((c for c,v in h.items() if "判定" in v), None)
                    if measured_col is None:
                        continue
                    table["columns"] = [{"key":"measured", "label":"实测结果", "excel_column":column_name(measured_col)}]
                for r in range(header+1, end):
                    point = rows.get(r,{}).get(point_col, "").strip()
                    if not re.fullmatch(r"[A-Za-z]\d*|Max\.?|Min\.?|Avg\.?|最大值?|最小值?|平均值?", point, re.I):
                        continue
                    item = {"item_id":stable_id(table_id, f"{column_name(point_col)}{r}"), "point":point,
                            "is_summary":bool(re.match(r"max|min|avg|最大|最小|平均",point,re.I)),
                            "unit":unit, "requirement":"", "status":"", "remark":"", "values":{},
                            "source_file":str(path), "source_relative":source_key, "sheet":sheet, "source_row":r}
                    if kind == "mask":
                        item["requirement"] = rows.get(r,{}).get(requirement_col, "")
                        item["status"] = rows.get(r,{}).get(status_col, "")
                    for desc in table["columns"]:
                        c = b.col_to_index(desc["excel_column"])
                        info = dict(cells.get((r,c), {"value":"", "formula":"", "formula_attributes":{}, "raw_value":None, "cell_type":"", "cell":f"{column_name(c)}{r}"}))
                        info["diagnostic"] = "formula_without_cache" if (info["formula"] or info["formula_attributes"]) and info["raw_value"] is None else "excel_error" if info["cell_type"]=="e" else ""
                        item["values"][desc["key"]] = info
                    item["raw_cells"] = {column_name(c):dict(info) for (rr,c),info in cells.items() if rr==r and c<=max(b.col_to_index(d["excel_column"]) for d in table["columns"])+3}
                    table["rows"].append(item)
                output[KINDS[kind]].append(table)
    return output


def measurement_rows(row: dict, kind: str) -> list[dict]:
    """Return source-backed rows without discarding independent measurement columns."""
    result = []
    for table in row.get(KINDS[kind], []):
        for item in table.get("rows", []):
            result.append({**item, "table":table})
    return result
