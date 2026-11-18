"""Audit final report JSON through read-only SQLite; never instantiate LibraryStore."""
import argparse
import copy
import hashlib
import json
import math
import sqlite3
from pathlib import Path

from image_statistics import image_samples


ORIGINAL_SHA256 = '408d327f8587e53539a2dfc45cecfe1427fbb03fb92528b33cefc667b5a8140f'
KEYS = {'image_stack': 'image_stack_tables', 'image_via': 'image_via_tables'}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def finite(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def direct_values(row, table, kind, basis, metric, overrides):
    """Independent direct table count: float/isfinite, no statistics parsing helpers."""
    values = {}
    deleted = set(overrides.get('deleted_rows', {}).get(f"{row['row_id']}|{kind}", []))
    for item in table.get('rows', []):
        category = item.get('category')
        allowed = (('metal',) if kind == 'image_stack' else
                   ('visible_diameter',) if metric == 'visible_diameter' else
                   ('left_wall', 'right_wall'))
        if category not in allowed or item['item_id'] in deleted:
            continue
        if item.get('is_placeholder') or item.get('auto_acquisition_excluded') or not item.get('acquisition_eligible', True):
            continue
        field = 'geometry_um' if basis == 'geometry' else 'measured'
        cells = overrides.get('cells', {})
        prefix = f"{row['row_id']}|{kind}|{item['item_id']}|"
        entry = cells.get(prefix + kind + '.' + field, cells.get(prefix + field))
        if entry is not None:
            raw = entry.get('value')
        elif basis == 'primary':
            raw = item.get('values', {}).get('measured', {}).get('value', item.get('measured'))
        else:
            raw = item.get('geometry_um')
            if raw is None:
                raw = next((o['geometry_um'] for o in item.get('observations', [])
                            if o.get('geometry_um') is not None), None)
        if str(item.get('unit', '')).lower() not in ('um', '\u00b5m', '\u03bcm', '\u5fae\u7c73'):
            continue
        if entry is None and not item.get('manual') and item.get('method') in (
                'candidate', '\u4ec5\u5019\u9009', 'pixels_only', '\u4ec5\u50cf\u7d20'):
            continue
        value = finite(raw)
        if value is not None:
            assert item['item_id'] not in values, 'Duplicate physical summary row identity'
            values[item['item_id']] = value
    return values


def audit(root, original):
    database = root / 'data' / 'pcb_library.sqlite'
    before = digest(database)
    original_before = digest(original)
    assert original_before == ORIGINAL_SHA256, 'Original user DB differs from approved SHA256'
    conn = sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        conn.execute('PRAGMA query_only=ON')
        rows = []
        for rid, data, project in conn.execute(
                'SELECT r.id,r.data,p.name FROM reports r JOIN projects p ON p.id=r.project_id '
                'WHERE r.deleted IS NULL AND r.purged=0 ORDER BY r.id'):
            row = json.loads(data)
            assert row['row_id'] == rid
            row['project_name'] = project
            rows.append(row)
        state = {key: json.loads(value) for key, value in conn.execute('SELECT key,value FROM state')}
    finally:
        conn.close()
    overrides = state.get('overrides', {})
    effective = copy.deepcopy(rows)
    for row in effective:
        for key, entry in overrides.get('cells', {}).items():
            parts = key.split('|')
            if len(parts) == 4 and parts[:3] == [row['row_id'], 'parent', '0']:
                row[parts[3]] = entry.get('value', '')
        for kind, table_key in KEYS.items():
            for saved in overrides.get('manual_rows', {}).get(f"{row['row_id']}|{kind}", []):
                table = next((t for t in row.get(table_key, []) if t['table_id'] == saved['table_id']), None)
                if table is None:
                    table = copy.deepcopy(saved['table'])
                    table['rows'] = []
                    row.setdefault(table_key, []).append(table)
                if not any(i['item_id'] == saved['item']['item_id'] for i in table['rows']):
                    table['rows'].append(copy.deepcopy(saved['item']))
    unmatched = [{'row_id': r['row_id'], 'pcb_code': r.get('pcb_code'),
                  'production_model': r.get('production_model'), 'sn_code': r.get('sn_code')}
                 for r in effective if not str(r.get('sn_code') or '').strip()]
    assert len(effective) == 81 and len(unmatched) == 1, 'Expected 81 reports, 80 nonempty SNs'
    groups = []
    totals = {}
    empty_checks = []
    via_engine = []
    for kind, table_key in KEYS.items():
        for basis in ('primary', 'geometry'):
            metrics = ('wall_thickness', 'visible_diameter') if kind == 'image_via' else ('metal',)
            for metric in metrics:
                samples, skipped = image_samples(effective, dict(kind=kind, basis=basis, via_metric=metric), overrides, state.get('ounce'))
                assert samples == [] and skipped == 0, 'Empty default group selection must sample nothing'
                assert image_samples(effective, dict(kind=kind, basis=basis, via_metric=metric,
                    group_ids=[]), overrides, state.get('ounce')) == ([], 0)
                empty_checks.append(dict(kind=kind, basis=basis, metric=metric, count=0))
        for row in effective:
            for table in row.get(table_key, []):
                gid = [str(row['row_id']), str(table['table_id'])]
                summary = table.get('rows', [])
                observations = [item for image in table.get('result', {}).get('images', []) for item in image.get('items', [])]
                record = dict(group_id=gid, kind=kind, sn_code=row.get('sn_code'),
                              letter=table.get('result', {}).get('letter'), summary_rows=len(summary),
                              engine_observations=len(observations),
                              attached_observations=sum(len(i.get('observations', [])) for i in summary), checks=[])
                if kind == 'image_via':
                    for image in table.get('result', {}).get('images', []):
                        for item in image.get('items', []):
                            via_engine.append(dict(group_id=gid, file=image.get('file_name'),
                                category=item.get('category'), geometry_um=finite(item.get('geometry_um')),
                                primary_um=finite(item.get('measured')), method=item.get('method'),
                                model=item.get('contour_measurement', {}).get('model')))
                for basis in ('primary', 'geometry'):
                    metrics = ('wall_thickness', 'visible_diameter') if kind == 'image_via' else ('metal',)
                    for metric in metrics:
                        filters = dict(kind=kind, basis=basis, via_metric=metric, group_ids=[gid])
                        samples, skipped = image_samples(effective, filters, overrides, state.get('ounce'))
                        expected = direct_values(row, table, kind, basis, metric, overrides)
                        actual = {s['item_id']: s['value'] for s in samples}
                        assert len(actual) == len(samples), 'Summary rows sampled more than once'
                        assert actual == expected, (gid, basis, metric, actual, expected)
                        assert all([str(s['row_id']), str(s['table_id'])] == gid for s in samples)
                        assert len(samples) <= len(summary), 'Observations must not multiply physical summary rows'
                        key = f'{kind}|{basis}|{metric}'
                        totals[key] = totals.get(key, 0) + len(samples)
                        record['checks'].append(dict(basis=basis, metric=metric, count=len(samples),
                            independent_direct_count=len(expected), skipped=skipped,
                            samples=[{k: s[k] for k in ('item_id', 'image_id', 'image_item_id', 'value', 'provenance')} for s in samples]))
                groups.append(record)
    combined_checks = []
    for kind in KEYS:
        ids = [g['group_id'] for g in groups if g['kind'] == kind]
        for basis in ('primary', 'geometry'):
            for metric in (('wall_thickness', 'visible_diameter') if kind == 'image_via' else ('metal',)):
                samples, skipped = image_samples(effective, dict(kind=kind, basis=basis,
                    via_metric=metric, group_ids=ids), overrides, state.get('ounce'))
                identities = {(s['row_id'], s['table_id'], s['item_id']) for s in samples}
                assert len(samples) == len(identities) == totals[f'{kind}|{basis}|{metric}']
                combined_checks.append(dict(kind=kind, basis=basis, metric=metric,
                    samples=len(samples), unique_physical_summary_rows=len(identities), skipped=skipped))
    assert digest(database) == before, 'Final database changed during audit'
    assert digest(original) == original_before, 'Original database changed during audit'
    valid_via = sum(i['geometry_um'] is not None for i in via_engine)
    return dict(success=True, database=str(database), readonly_sqlite=True,
        final_database_sha256_before=before, final_database_sha256_after=digest(database),
        original_database=str(original), original_database_sha256_before=original_before,
        original_database_sha256_after=digest(original), reports=len(effective), nonempty_sn=80,
        unmatched_sn=unmatched, empty_default_groups=empty_checks, totals=totals, groups=groups,
        combined_group_checks=combined_checks,
        summary_rows=sum(g['summary_rows'] for g in groups),
        engine_observations=sum(g['engine_observations'] for g in groups),
        via_engine_observations=via_engine, via_valid_geometry_observations=valid_via,
        via_prior_expected_geometry_count=9, via_geometry_count_matches_prior=valid_via == 9,
        limitations=['SN remains unmatched for one report; no inferred replacement.',
                    'Geometry candidates remain missing, never zero; original annotations remain primary.',
                    'Engine observation counts and physical summary sample counts are distinct.',
                    'Counts describe persisted final report JSON, not a rerun of image recognition.',
                    f'Via engine valid geometry count is {valid_via}; prior six-image expectation was 9.'])


def main():
    workspace = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path(r'E:\AI_TempFile\pcb_v15_validated'))
    parser.add_argument('--original-db', type=Path, default=workspace / '\u6570\u636e\u5904\u7406\u5de5\u5177/data/pcb_library.sqlite')
    parser.add_argument('--output', type=Path, default=workspace / '\u6570\u636e\u5904\u7406\u5de5\u5177/\u7a33\u5065\u6d4b\u91cf\u9a8c\u8bc1/v15.0/\u56fe\u7247\u7edf\u8ba1\u5b9e\u6837\u9a8c\u6536.json')
    args = parser.parse_args()
    result = audit(args.root, args.original_db)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps({k: result[k] for k in ('success', 'reports', 'nonempty_sn', 'unmatched_sn', 'totals', 'via_valid_geometry_observations')}, ensure_ascii=True))
    print(str(args.output))


if __name__ == '__main__':
    main()
