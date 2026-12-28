"""Read repeated layer/requirement/result columns without fixed sheet coordinates."""
import re


def parse_stack(rows_by_sheet):
    import excel_dataset_builder as b
    result = []
    for sheet, rows in rows_by_sheet:
        if not any('铜厚及介质层厚度' in ''.join(row) for row in rows):
            continue
        for index, header in enumerate(rows):
            groups = []
            for col, value in enumerate(header):
                if b.normalize_label(value) not in ('层数', '层号'):
                    continue
                stop = next((c for c in range(col + 1, len(header))
                             if b.normalize_label(header[c]) in ('层数', '层号')), len(header))
                requirement = next((c for c in range(col + 1, stop) if '要求' in header[c]), None)
                measured = next((c for c in range(col + 1, stop)
                                 if b.normalize_label(header[c]) in ('实际', '实测', '实测值', '实测结果')), None)
                if requirement is not None and measured is not None:
                    groups.append((col, requirement, measured))
            if not groups:
                continue
            # Existing top/bom templates retain their established parser and split requirement columns.
            if not any(col < len(row) and re.fullmatch(r'\d+', row[col].strip())
                       for row in rows[index + 1:index + 9] for col, _, _ in groups):
                continue
            headings = {}
            for row in rows[max(0, index - 3):index]:
                for col, text in enumerate(row):
                    if '介质层厚度' in text:
                        headings[col] = ('dielectric', text)
                    elif '铜厚' in text:
                        headings[col] = ('metal', text)
            for row_index in range(index + 1, len(rows)):
                row = rows[row_index]
                accepted = False
                for col, requirement_col, measured_col in groups:
                    label = row[col].strip() if col < len(row) else ''
                    label = re.sub(r'\s+', '', label)
                    dielectric = re.fullmatch(r'L(\d+)\s*[-－–]\s*L(\d+)', label, re.I)
                    metal = re.fullmatch(r'(?:L)?(\d+)', label, re.I)
                    if not (dielectric or metal):
                        continue
                    accepted = True
                    kind = 'dielectric' if dielectric else 'metal'
                    heading = next((headings[c] for c in sorted(headings, reverse=True) if c <= col), None)
                    if heading and heading[0] != kind:
                        continue
                    unit_match = re.search(r'单位\s*[:：]?\s*(μm|µm|um|mm|mil|cm|inch)', heading[1], re.I) if heading else None
                    unit = b.normalize_length_unit(unit_match[1]) if unit_match else ''
                    raw_requirement = row[requirement_col].strip() if requirement_col < len(row) else ''
                    measured = row[measured_col].strip() if measured_col < len(row) else ''
                    source_cell = b.excel_column(measured_col + 1) + str(row_index + 1)
                    result.append(b.StackupRow(
                        row_order=len(result) + 1, source_page=0,
                        row_label=f'L{int(metal[1])}' if metal else f'L{int(dielectric[1])}-L{int(dielectric[2])}',
                        layer_type=kind, comparator=b.normalize_comparator(raw_requirement[:1]) if raw_requirement[:1] in ('≥','≤','>','<','≧','≦') else '',
                        requirement=raw_requirement, unit=unit, measured=b.clean_number(measured),
                        ounce_category='', anomaly_status='', metal_position='', status='',
                        source_line=f'{sheet} {source_cell}: ' + ' | '.join(v for v in row if v),
                        sheet=sheet, source_cell=source_cell, source_row=row_index + 1,
                        requirement_cell=b.excel_column(requirement_col + 1) + str(row_index + 1),
                        diagnostic='' if unit else 'unknown_unit'))
                if not accepted and any(row):
                    break
    return sorted(result, key=lambda item: (int(re.search(r'\d+', item.row_label)[0]), item.layer_type != 'metal'))


def layer_evidence(stack, declared):
    metals = [int(re.fullmatch(r'L(\d+)', item.row_label, re.I)[1])
              for item in stack if item.layer_type == 'metal' and re.fullmatch(r'L(\d+)', item.row_label, re.I)]
    unique = set(metals)
    identities = [(item.sheet, item.row_label.upper()) for item in stack if item.layer_type == 'metal']
    complete = len(identities) == len(set(identities)) and len(unique) >= 2 and unique == set(range(1, max(unique) + 1))
    count = declared or (max(unique) if complete else None)
    warnings = []
    if stack and (not complete or (declared and declared != len(unique))):
        warnings.append(f'叠层数量或层号不一致：报告层数{declared or "未标注"}，金属记录{len(metals)}，唯一层号{len(unique)}')
    dielectrics = [(item.sheet, item.row_label.upper()) for item in stack if item.layer_type == 'dielectric']
    if complete and (len(dielectrics) != len(set(dielectrics)) or {v for _,v in dielectrics} != {f'L{i}-L{i+1}' for i in range(1, len(unique))}):
        warnings.append('介质层号缺失、重复或非相邻层，请核对源报告')
    return count, warnings, '报告明确层数' if declared else '完整连续叠层表' if complete else '层数证据不足'
