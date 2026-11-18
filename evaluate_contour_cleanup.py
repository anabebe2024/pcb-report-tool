"""Read cached observations only; write isolated evidence, never open the working store."""
import json, sqlite3
from pathlib import Path
from contour_metrology import analyze_pairs, parameters, modules
from contour_noise import unreliable_spans

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/样本评估/20261109_轮廓过滤与标注直读'
STORE=ROOT/'数据处理工具/样本评估/20261108_v15.8.1验证/审核库'


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect((STORE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True)
    _,np=modules();entries=[]
    for (raw,) in conn.execute("select data from image_group_view_cache where json_extract(data,'$.kind')='image_stack'"):
        table=json.loads(raw);group=table['result']
        if not any(sn in group['pcb_code'] for sn in ('GC202508-2718','GC202602-2936')):continue
        for image in group['images']:
            for item in image['items']:
                if item['category']!='metal' or not item.get('contour_measurement'):continue
                result=item['contour_measurement'];attempts=result.get('resampling',{}).get('attempts',[])
                result=attempts[0]['result'] if attempts else result
                a,b=result['raw_boundaries'];t=np.array([p[0] for p in a]);upper=np.array([p[1] for p in a]);lower=np.array([p[1] for p in b])
                states=result.get('original_validity',result['validity']);bad,spans=unreliable_spans(t,upper,lower,states,parameters())
                newstates=['interior_edge_noise' if bad[i] and s=='valid' else s for i,s in enumerate(states)]
                # The experiment excludes those positions without filling their measurements.
                candidate=analyze_pairs(t,upper,lower,validity=['manual_exclusion' if s=='interior_edge_noise' else s for s in newstates])
                scale=image['calibration'].get('um_per_pixel')
                entries.append(dict(file=image['file_name'],group=group['letter'],layer=item.get('layer_number'),
                    before_px=result['representative_px'],after_px=candidate['representative_px'],scale=scale,
                    excluded_points=int(bad.sum()),spans=spans,reasons=candidate['joint_fit']['reasons']))
    conn.close();(OUT/'独立过滤实验.json').write_text(json.dumps(entries,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(entries,ensure_ascii=False))


if __name__=='__main__':main()
