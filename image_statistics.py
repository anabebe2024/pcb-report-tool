"""Read-only sampling of effective image summary rows (never dense pixels)."""
import math
import re
from measurement_units import normalize,scalar_um

from excel_dataset_builder import extract_sn_code, ounce_category
from statistics_filters import matches_selection

IMAGE_KEYS = {'image_stack': 'image_stack_tables', 'image_via': 'image_via_tables'}


def resolve_geometry_um(item):
    """Unrounded display geometry: current cell, then first non-null observation."""
    return resolve_geometry_source(item)['raw_value']


def resolve_geometry_source(item):
    """Resolve display geometry with the exact source image and engine item IDs.

    item_id remains the summary row identity; image_item_id identifies its observation.
    """
    source = item
    if item.get('source_selection',{}).get('policy')=='intermediate_order':
        return dict(raw_value=item.get('geometry_um'),image_id=item.get('image_id',''),item_id=item.get('item_id',''),image_item_id=item.get('image_item_id',''),source=item,from_observation=False)
    fallback = item.get('geometry_um') is None
    if fallback:
        observations=item.get('observations', [])
        source = next((o for o in (reversed(observations) if item.get('source_selection') else observations)
                       if o.get('geometry_um') is not None), {})
    return dict(raw_value=source.get('geometry_um'),
                image_id=source.get('image_id', item.get('image_id', '')),
                item_id=item.get('item_id', ''),
                image_item_id=source.get('item_id', '') if fallback else item.get('image_item_id', ''),
                source=source, from_observation=fallback and bool(source))


def row_sn_code(row):
    """An explicit blank SN is a user value, not a request for extraction."""
    return row['sn_code'] if 'sn_code' in row else extract_sn_code(row.get('pcb_code', ''))


def group_options(rows, kind):
    """Return stable (row_id, table_id) identities with SN/letter/batch labels."""
    result={}
    for row in rows:
        sn=row_sn_code(row) or '未识别SN'
        for table in row.get(IMAGE_KEYS[kind], []):
            stamp=str(table.get('created_at') or row.get('production_batch', ''))
            if re.match(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}',stamp):
                stamp=stamp[:16].replace('-','').replace('T',' ').replace(':','')
            gid=(str(row['row_id']),str(table['table_id']))
            result[gid]=' / '.join((sn,str(table.get('result',{}).get('letter') or table.get('title','')),
                                   stamp,str(table['table_id'])[:6]))
    return result


def default_group_ids(selection):
    if not selection:
        return []
    rid, kind, item = selection
    tid = item.get('_table', {}).get('table_id')
    return [(str(rid), str(tid))] if kind in IMAGE_KEYS and tid else []


def _number(value):
    if isinstance(value, bool):
        return None
    if not re.fullmatch(r'\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*(?:[uµμ]m|微米)?\s*', str(value)):
        return None
    result = float(re.sub(r'\s*(?:[uµμ]m|微米)\s*$', '', str(value)).strip())
    return result if math.isfinite(result) else None


def image_samples(rows, filters, overrides=None, thresholds=None):
    """Return (samples, skipped); group_ids defaults to empty, basis is singular."""
    kind = filters['kind']
    basis = filters.get('basis', 'primary')
    if basis not in ('primary', 'geometry'):
        raise ValueError('basis must be primary or geometry')
    groups = {tuple(g) for g in (filters.get('group_ids') or [])}
    samples, skipped = [], 0
    cells = (overrides or {}).get('cells', {})
    deleted_rows = (overrides or {}).get('deleted_rows', {})
    for row in rows:
        deleted = set(deleted_rows.get(f"{row['row_id']}|{kind}", []))
        sn = row_sn_code(row)
        if any(not matches_selection(value, filters.get(key)) for key, value in (
            ('sn_code', sn), ('date', row.get('date_yyyymm', '')),
            ('project', row.get('project_name', '')), ('manufacturer', row.get('manufacturer', '')),
            ('pcb_type', row.get('pcb_type', '')), ('layer_category', row.get('layer_count_category', '')),
            ('resin', row.get('resin_plug_category', '')))):
            continue
        date = str(row.get('date_yyyymm', ''))
        if filters.get('date_from') and date < filters['date_from'].replace('-', ''):continue
        if filters.get('date_to') and date > filters['date_to'].replace('-', ''):continue
        for table in row.get(IMAGE_KEYS[kind], []):
            gid = (str(row['row_id']), str(table['table_id']))
            if gid not in groups:continue
            if table.get('review_editor',{}).get('invalid_structure'):
                skipped+=len(table.get('rows',[]));continue
            if kind=='image_stack' and 'result' in table:
                from layer_sequence import admission
                if not admission(table['result'])['statistics_allowed']:
                    skipped+=sum(r.get('item_id') not in deleted for r in table.get('rows',[]))
                    continue
            from measurement_structure import effective_item,conflicts
            effective_rows=[effective_item(item,row['row_id'],kind,cells) for item in table.get('rows',[])]
            if kind=='image_stack' and any(a is not b for a,b in zip(effective_rows,table.get('rows',[]))) and conflicts(effective_rows,table.get('result',{}).get('expected_layers')):
                skipped+=len(effective_rows);continue
            for original in effective_rows:
                if original.get('item_id') in deleted:continue
                category = original.get('category', '')
                layer = str(original.get('layer', ''))
                if kind == 'image_via':
                    metric = filters.get('via_metric', 'wall_thickness')
                    allowed = ('visible_diameter',) if metric == 'visible_diameter' else ('left_wall', 'right_wall')
                    if category not in allowed or (metric == 'wall_thickness' and not matches_selection(category, filters.get('wall_side'))):continue
                elif not matches_selection(category,filters.get('materials',['metal'])) or not matches_selection(layer, filters.get('point')):continue
                requested_field='geometry_um' if basis=='geometry' else 'measured'
                from measurement_decision import manual_entry,pending
                proposed=cells.get(f"{row['row_id']}|{kind}|{original['item_id']}|{kind}.{requested_field}",
                                   cells.get(f"{row['row_id']}|{kind}|{original['item_id']}|{requested_field}"))
                ordered=original.get('source_selection',{}).get('policy')=='intermediate_order'
                manual_value=original.get('manual_geometry') if ordered and basis=='geometry' else original.get('manual')
                manual_material=manual_entry(proposed) or bool(manual_value)
                from image_materials import mask_fallback_allowed
                fallback_mask=category=='solder_mask' and (original.get('replacement_applied') if ordered else mask_fallback_allowed(original,table.get('result'))) and basis=='primary' and filters.get('include_replacements',False)
                if original.get('historical_unmatched'):
                    skipped+=1;continue
                if (original.get('is_placeholder') or original.get('auto_acquisition_excluded') or not original.get('acquisition_eligible', True)) and not manual_material and not fallback_mask:
                    skipped += 1
                    continue
                if basis=='primary' and pending(original,proposed) and not fallback_mask:
                    skipped+=1;continue
                item = dict(original)
                field = 'geometry_um' if basis == 'geometry' else 'measured'
                entry = cells.get(f"{row['row_id']}|{kind}|{item['item_id']}|{kind}.{field}",
                                  cells.get(f"{row['row_id']}|{kind}|{item['item_id']}|{field}"))
                resolution = resolve_geometry_source(item) if basis == 'geometry' else dict(
                    raw_value=item.get('values', {}).get('measured', {}).get('value', item.get('measured')),
                    image_id=item.get('image_id', ''), image_item_id=item.get('image_item_id', ''), source=item)
                raw = resolution['raw_value']
                manual = entry is not None or bool(manual_value)
                if entry is not None:
                    raw = entry.get('value')
                    resolution = dict(raw_value=raw, image_id=entry.get('source_image_id',item.get('image_id', '')),
                                      image_item_id=entry.get('source_image_item_id',item.get('image_item_id', '')), source=item)
                replaced=False
                if category=='solder_mask' and not manual:
                    from image_materials import mask_display
                    replacement,replaced=(raw,bool(item.get('replacement_applied'))) if ordered else mask_display(item,filters.get('mask_rule'),table.get('result'))
                    if replaced and not filters.get('include_replacements',False):skipped+=1;continue
                    if basis=='primary':raw=replacement
                source_unit=(entry.get('source_unit') if entry else None) or ('um' if basis=='geometry' and (not entry or normalize(item.get('unit',''))) else item.get('unit',''))
                if not normalize(source_unit) or (not manual and not fallback_mask and pending(item)):
                    skipped += 1
                    continue
                value = scalar_um(raw,source_unit)
                if value is None:
                    skipped += 1
                    continue
                count = table.get('result', {}).get('expected_layers') or row.get('metal_layer_count')
                match = re.fullmatch(r'(?:L|Metal-)(\d+)', layer, re.I) if category=='metal' else None
                position = '未定位'
                try:count = int(count)
                except (TypeError, ValueError, OverflowError):count = 0
                if match and count:
                    n = int(match.group(1))
                    if 1 <= n <= int(count):position = '外层' if n in (1, int(count)) else '内层'
                ounce = (ounce_category(str(value), 'metal', thresholds, position) if position != '未定位' else '未判定') if kind == 'image_stack' and category=='metal' else ''
                if kind == 'image_stack' and category=='metal' and (not matches_selection(position, filters.get('position')) or not matches_selection(ounce, filters.get('ounce'))):continue
                provenance = 'manual_override' if entry is not None else 'manual' if manual else 'annotation' if item.get('method') in ('annotation', '图中标注') and basis == 'primary' else 'automatic'
                if entry and entry.get('confirmation_type')=='candidate_accept':provenance='user_confirmed'
                if replaced and basis=='primary':provenance='replacement'
                sampling=resolution['source'].get('contour_measurement',{}).get('resampling',{})
                if not sampling:
                    observed=next((o for o in item.get('observations',[]) if o.get('image_id')==resolution['image_id'] and o.get('item_id')==resolution['image_item_id']),{})
                    sampling=observed.get('contour_measurement',{}).get('resampling',{})
                attempt=next((a for a in sampling.get('attempts',[]) if a['round']==sampling.get('selected_round')), {}) if sampling.get('published') else {}
                if attempt and provenance=='automatic':provenance='automatic_local_sampling'
                sample = {k: str(row.get(k, '')) for k in ('pcb_code', 'pcb_type', 'project_name', 'manufacturer', 'date_yyyymm', 'layer_count_category', 'resin_plug_category')}
                image = next((i for i in table.get('result', {}).get('images', []) if i.get('image_id') == resolution['image_id']), {})
                source_row = next((i for i in table.get('rows', []) if i.get('image_id') == resolution['image_id']), {})
                filename = image.get('file_name') or source_row.get('sheet', '')
                file = table.get('files', {}).get(filename, {})
                source_path = source_row.get('source_file') or file.get('path') or file.get('name') or filename
                sample.update(row_id=row['row_id'], table_id=table['table_id'], group_id=table['table_id'],
                    group_label=group_options([row], kind)[gid], image_id=resolution['image_id'], item_id=item['item_id'],
                    image_item_id=resolution['image_item_id'], sn_code=sn, basis=basis, provenance=provenance,
                    kind=kind, point=layer, row_label=layer, hole_type=category, measurement_column=field,
                    metal_position=position if kind == 'image_stack' else '', ounce_category=ounce,
                    value=value, raw_value=raw, raw_source=resolution['source'],replacement_applied=replaced,
                    material_category=category,original_geometry_um=item.get('geometry_um'),sampling_round=attempt.get('round',''),retained_fraction=attempt.get('original_scan_coverage',''),
                    confirmation_type=(entry or {}).get('confirmation_type',''),confirmed_at=(entry or {}).get('confirmed_at',''),
                    source_pdf=source_path, sheet=filename, cell='')
                samples.append(sample)
    return samples, skipped
