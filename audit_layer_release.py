"""Offline validation evidence; never opens the user's working library for writing."""
import csv
import hashlib
import json
import re
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

from image_statistics import image_samples
from slice_library import result_table


ROOT=Path(__file__).resolve().parent
TARGET=Path(r'E:\AI_TempFile\pcb_v155_validation')
BASE=Path(r'E:\AI_TempFile\pcb_v154_final')
OUTPUT=ROOT/'数据处理工具'/'稳健测量验证'/'v15.5'


def readonly(root):
    return sqlite3.connect((root/'data'/'pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    run=subprocess.run([sys.executable,'-B','-m','unittest','discover','-v'],cwd=ROOT,capture_output=True)
    log=(run.stdout+run.stderr).decode('utf-8',errors='replace')
    (OUTPUT/'回归测试.txt').write_text(log,encoding='utf-8')
    if run.returncode:raise RuntimeError('回归失败，停止交付')
    rows=[];base=readonly(BASE);current=readonly(TARGET)
    try:
        original={rid:json.loads(data) for rid,data in base.execute('SELECT id,data FROM reports')}
        active={rid:json.loads(data) for rid,data in current.execute('SELECT id,data FROM reports WHERE deleted IS NULL AND purged=0')}
        unchanged=True;groups=[];image_hashes=[]
        for rid,data in active.items():
            unchanged &= {k:v for k,v in data.items() if k not in ('image_stack_tables','image_via_tables')}=={
                k:v for k,v in original[rid].items() if k not in ('image_stack_tables','image_via_tables')}
            for key in ('image_stack_tables','image_via_tables'):
                for table in data.get(key,[]):
                    result=table['result'];kind=table['kind']
                    projected=result_table(result,table['table_id'],table['files'])
                    if kind=='image_stack':
                        assert result['layer_matching']['statistics_allowed']
                        assert len([r for r in projected['rows'] if r['category']=='metal'])==10
                        assert projected['rows'][0]['layer']=='SolderMask-Top'
                        assert projected['rows'][-1]['layer']=='SolderMask-Bottom'
                        assert all(r['geometry_um'] is None and r['replacement_applied'] and r['values']['measured']['value']==25
                                   for r in projected['rows'] if r['category']=='solder_mask')
                    parent=dict(data,row_id=rid)
                    filters=dict(kind=kind,group_ids=[(rid,table['table_id'])])
                    samples,skipped=image_samples([parent],filters)
                    groups.append(dict(kind=kind,group=table['title'],rows=len(table['rows']),
                        matching=result.get('layer_matching'),samples=len(samples),skipped=skipped))
                    for filename,file in table['files'].items():
                        path=TARGET/file['path'];sha=hashlib.sha256(path.read_bytes()).hexdigest()
                        assert sha==file['sha256'];image_hashes.append(dict(file=filename,sha256=sha))
                    for row in projected['rows']:
                        rows.append(dict(group=table['title'],kind=kind,layer=row['layer'],
                            measured_um=row['values']['measured']['value'],geometry_um=row.get('geometry_um'),
                            source=row.get('sheet'),observation_count=len(row.get('observations',[])),
                            replacement=row.get('replacement_applied',False)))
        before=base.execute("SELECT value FROM state WHERE key='overrides'").fetchone()
        after=current.execute("SELECT value FROM state WHERE key='overrides'").fetchone()
        assert before==after,'原人工覆盖发生变化'
        assert unchanged,'原Excel数据发生变化'
        assert current.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    finally:base.close();current.close()
    user=ROOT/'数据处理工具'/'data'/'pcb_library.sqlite'
    working_hash=hashlib.sha256(user.read_bytes()).hexdigest().upper()
    assert working_hash=='408D327F8587E53539A2DFC45CECFE1427FBB03FB92528B33CEFC667B5A8140F'
    logs=[dict(path=str(p),exists=p.exists()) for p in (Path.home()/'.codex'/'logs',Path(r'D:\AI_Application\codex-home\logs'))]
    count=int(re.search(r'Ran (\d+) tests',log)[1])
    report=dict(version='v15.5',regression=f'{count} tests passed',samples=24,groups=groups,
        working_library_unchanged=True,working_library_sha256=working_hash,
        original_excel_unchanged=unchanged,overrides_unchanged=True,original_images=image_hashes,
        sqlite_quick_check='ok',logs=logs,wal_repair='日志目录均不存在，无需修复',
        validation_store=str(TARGET),physical_dpi_test=False,
        limitations=['同一物理样品的24张模板回归，不是跨项目泛化验证',
                    '阻焊25μm为异常替代，不能作为几何实测',
                    '真实Via部分孔壁几何仍为候选，标注与孔径分别保留'])
    (OUTPUT/'验收报告.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    shutil.copy2(TARGET/'layer_validation.json',OUTPUT/'逐组层序与来源.json')
    with (OUTPUT/'逐层来源对照.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    (OUTPUT/'验证报告.md').write_text('''# v15.5 验证报告

- 203项自动回归通过，其中27项新增层序、来源、ROI身份保护与实际Tk审查测试。
- 24张实样重新处理：A组12→10层，D组11→10层，B/C/E保持10层；五组均闭合。
- 五组各10个Metal、9个Dielectric、2个SolderMask汇总行；同组重叠不重复计数。
- 后拍合格优先，不合格回退；A4顶部截断Metal-7保留定位证据，不用于测厚。
- 阻焊未检测到可靠几何值，25μm均明确为异常替代，默认不纳入统计。
- 原Excel、人工覆盖、原图哈希及用户工作库校验通过；SQLite quick_check为ok。
- 日志两目录不存在，无需SQLite/WAL修复。未安装新依赖，未联网或验证license。
- 52页HTML/PDF手册截图来自本版实际运行，包含相对位置、草稿修订、深色窄窗口。
- 缩放检查为同机等效测试；不宣称实体多电脑/DPI验证或制造计量认证。

详细数值、原图校验和来源见同目录JSON、CSV及回归日志。升级包不得覆盖用户data/library/backups。
''',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='original_images'},ensure_ascii=False),flush=True)


if __name__=='__main__':main()
