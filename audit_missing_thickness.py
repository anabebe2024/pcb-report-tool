"""Read-only inventory of absent measurements, separate from experimental candidates."""
import csv,html,json,sqlite3
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).parent
BASE=ROOT/'数据处理工具/样本评估'
STORE=BASE/'20261107_层序与观测优选审核/审核库'
OUT=BASE/'20261108_未提取厚度清单'


def main():
    OUT.mkdir(exist_ok=True)
    conn=sqlite3.connect((STORE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    saved=conn.execute("SELECT value FROM state WHERE key='overrides'").fetchone()
    overrides=json.loads(saved[0]) if saved else {}
    rows=[];replaced=[];pixels=[];groups=0
    for field,kind in [('image_stack_tables','image_stack'),('image_via_tables','image_via')]:
        for rid,sn,raw in conn.execute("SELECT r.id,json_extract(r.data,'$.sn_code'),json_remove(t.value,'$.history') FROM reports r,json_each(r.data,?) t WHERE r.deleted IS NULL",('$.'+field,)):
            table=json.loads(raw);groups+=1
            for row in table['rows']:
                iid=row['item_id']
                if iid in overrides.get('deleted_rows',{}).get(f'{rid}|{kind}',[]):continue
                cell=overrides.get('cells',{}).get(f'{rid}|{kind}|{iid}|{kind}.measured')
                value=cell.get('value') if cell else row['values']['measured']['value']
                entry=dict(SN=sn,组=table['result']['letter'],数据区=kind,类别=row['category'],层或位置=row['layer'],
                           主测量=value,几何值=row.get('geometry_um'),单位=row['unit'],来源=row.get('sheet',''),
                           原因=row.get('remark',''),层序状态=table['result'].get('layer_matching',{}).get('state','via'),
                           父级ID=rid,图片组ID=table['table_id'],行ID=iid)
                if value is None or value=='':rows.append(entry)
                elif row.get('replacement_applied') or '异常替代' in row.get('method',''):replaced.append(entry)
                elif row.get('unit')=='px':pixels.append(entry)
    conn.close()
    experiment=json.loads((BASE/'20261107_三轮重采样评估/三轮评估结果.json').read_text(encoding='utf-8'))
    recovered=[]
    for case in experiment['cases']:
        if not case['rounds'][0]['accepted'] and case['rounds'][-1]['accepted']:
            recovered.append(dict(sn=case['sn'],group=case['group'],layer=case['layer'],value=case['rounds'][-1]['representative_px']*case['scale']))
    columns=list(rows[0])
    for name,items in [('主值空缺清单.csv',rows),('阻焊替代值_非实测.csv',replaced)]:
        with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=columns);writer.writeheader();writer.writerows(items)
    counts=Counter((r['数据区'],r['类别']) for r in rows)
    summary=dict(groups=groups,missing=len(rows),categories=[dict(kind=k[0],category=k[1],count=v) for k,v in counts.items()],
                 replacement_count=len(replaced),pixels_only_count=len(pixels),experimental_recoveries_not_saved=recovered,
                 logs={str(p):p.exists() for p in [Path.home()/'.codex/logs',Path('D:/AI_Application/codex-home/logs')]})
    (OUT/'统计.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    body=['<h1>尚未提取厚度与孔径清单</h1><p>2026-11-08，只读核对11月7日层序审核库中的当前主值，排除用户删除行并应用已保存的主值修订。三轮重采样仍是独立实验，没有写入此库。</p>']
    body.append('<h2>本轮三轮采样实验</h2><p>仍未恢复：2718 A组Metal-4；3093 A组A2照片Metal-7观测。后者在A3照片已有71.135μm几何值，因此不是该组汇总Metal-7缺失。</p>')
    body.append('<p>实验恢复但尚未写入：'+html.escape('；'.join(f"{r['sn']} {r['group']} Metal-{r['layer']}：{r['value']:.3f}μm" for r in recovered))+'。</p>')
    body.append('<h2>全库当前主值空缺</h2><p>以下按图片组汇总行计数，不是独立PCB数量。不同组分别列出，不跨组混合。空值不必然代表算法错误，原因可能为截断、层序、边界证据不足等；详细原因沿用现有诊断，尚未逐项重新审核。</p>')
    body.append('<p>总空缺行：'+str(len(rows))+'；其中包含未识别占位行。异常阻焊替代值：'+str(len(replaced))+'条（非实测）；仅像素值：'+str(len(pixels))+'条。</p>')
    body.append('<table><tr><th>数据区</th><th>类别</th><th>空缺数</th></tr>'+''.join(f'<tr><td>{html.escape(k[0])}</td><td>{html.escape(k[1])}</td><td>{v}</td></tr>' for k,v in counts.items())+'</table>')
    body.append('<p><a href="主值空缺清单.csv">下载完整空缺清单CSV</a> · <a href="阻焊替代值_非实测.csv">下载阻焊替代值清单</a></p><h2>逐项清单</h2><table><tr><th>SN</th><th>组</th><th>类别</th><th>层/位置</th><th>来源</th><th>诊断</th></tr>')
    for row in rows:
        body.append('<tr>'+''.join('<td>'+html.escape(str(row[key] or ''))+'</td>' for key in ['SN','组','类别','层或位置','来源','原因'])+'</tr>')
    body.append('</table>')
    (OUT/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>未提取厚度清单</title><style>body{font:15px Microsoft YaHei,sans-serif;margin:30px;background:#f5f6f8;color:#202124;line-height:1.7}table{border-collapse:collapse;background:white}th,td{border:1px solid #d9dde3;padding:8px;vertical-align:top}td{max-width:500px;overflow-wrap:anywhere}</style>'+''.join(body),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False))


if __name__=='__main__':main()
