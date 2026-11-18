"""Read-only business-data audit and regression evidence for joint contour releases."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import unittest
from library_store import APP_VERSION


def read_store(root):
    db=root/'data'/'pcb_library.sqlite'
    conn=sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        rows={rid:json.loads(data) for rid,data in conn.execute('SELECT id,data FROM reports')}
        states=dict(conn.execute('SELECT key,value FROM state'))
        return rows,states,hashlib.sha256(db.read_bytes()).hexdigest()
    finally:conn.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--store',type=Path,required=True);args=parser.parse_args()
    root=Path(__file__).resolve().parent;out=root/'数据处理工具'/'稳健测量验证'/APP_VERSION;out.mkdir(parents=True,exist_ok=True)
    original,states,before=read_store(root/'数据处理工具');processed,after_states,_=read_store(args.store)
    differences=[];sn_backfill=[];observations=0;models={};b1=None;a4=None;clipped=[];b4=[];e3=None;e4=None
    for rid,row in original.items():
        other=processed[rid]
        for key in row.keys()|other.keys():
            if key=='sn_code' and key not in row:
                from excel_dataset_builder import extract_sn_code
                assert other[key]==extract_sn_code(row.get('pcb_code',''))
                sn_backfill.append(rid);continue
            if key not in ('image_stack_tables','image_via_tables') and row.get(key)!=other.get(key):
                differences.append([rid,key])
    assert not differences,differences
    assert states.get('overrides')==after_states.get('overrides'),'用户覆盖或锁定发生变化'
    for row in processed.values():
        for key in ('image_stack_tables','image_via_tables'):
            for table in row.get(key,[]):
                for image in table['result']['images']:
                    for item in image['items']:
                        if item['category'] in ('dielectric','solder_mask'):continue
                        result=item['contour_measurement'];observations+=1
                        model=result['model'] if item.get('acquisition_eligible',True) else 'excluded'
                        models[model]=models.get(model,0)+1
                        if model=='excluded':
                            assert item['measured'] is None and item['geometry_um'] is None and result['profile']==[]
                            assert not any(o['image_id']==image['image_id'] and o['item_id']==item['item_id']
                                for row in table['rows'] if not row.get('auto_acquisition_excluded')
                                for o in row.get('observations',[]))
                            clipped.append({'file':image['file_name'],'local_index':item['local_index'],'reason':item['frame_clipping']})
                        assert result['version']==4 and result['joint_fit']
                        for sample in result['profile']:
                            assert result['effective_mask'][sample['index']]
                            assert result['validity'][sample['index']]=='valid'
                        q=result['quality']
                        assert q['effective_pair_count']+q['unknown_count']+q['excluded_count']+q['no_metal_count']==len(result['validity'])
                        if image['file_name'].endswith('LS-L10-B1.jpg') and item['local_index']==1:
                            b1={'geometry_um':item['geometry_um'],'joint_fit':result['joint_fit'],'quality':q}
                        if image['file_name'].endswith('LS-L10-A4.jpg') and item['local_index']==4:
                            a4={'geometry_um':item['geometry_um'],'joint_fit':result['joint_fit'],
                                'gap_recovery':result['gap_recovery'],'quality':q}
                        if image['file_name'].endswith('LS-L10-B4.jpg') and item['local_index'] in (2,4):
                            assert result['joint_fit']['accepted'] and item['geometry_um'] is not None
                            b4.append({'local_index':item['local_index'],'geometry_um':item['geometry_um'],
                                'joint_fit':result['joint_fit'],'edge_extraction':{k:v for k,v in result['edge_extraction'].items() if k!='paired_outer_faces'}})
                        if image['file_name'].endswith('LS-L10-E3.jpg') and item['local_index']==4:
                            edge=result['edge_extraction'];evidence=edge['near_frame_contrast']
                            assert evidence['complete'] and not item['frame_clipping']['excluded']
                            assert not edge['chromatic_support']['enabled']
                            assert 8<item['geometry_um']<16 and result['quality']['accepted']
                            e3={'geometry_um':item['geometry_um'],'model':result['model'],'evidence':evidence}
                        if image['file_name'].endswith('LS-L10-E4.jpg') and item['local_index']==3:
                            assert result['joint_fit']['accepted'] and 60<item['geometry_um']<75
                            assert result['quality']['joint_pair_coverage']>=.6
                            assert result['quality']['unknown_count']>0
                            assert result['edge_extraction']['gap_background_evidence']['positions']
                            assert item['measured']==item['annotated_um']
                            e4={'geometry_um':item['geometry_um'],'annotation_um':item['annotated_um'],
                                'joint_fit':result['joint_fit'],'quality':result['quality']}
    assert b1 and b1['joint_fit']['accepted'] and 65<b1['geometry_um']<72
    assert a4 and a4['joint_fit']['accepted'] and 60<a4['geometry_um']<75
    assert any(r.get('excluded_points',0)>9 for r in a4['gap_recovery'])
    assert any(r.get('monotonic_endcap_trends') for r in a4['gap_recovery'])
    assert any(r['file'].endswith('LS-L10-A4.jpg') and r['local_index']==1 for r in clipped)
    assert len(b4)==2
    assert e3
    assert e4
    stream=io.StringIO();suite=unittest.defaultTestLoader.discover(str(root),pattern='test_*.py')
    regression=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
    _,_,after=read_store(root/'数据处理工具');assert before==after
    report={'tests':regression.testsRun,'failures':len(regression.failures),'errors':len(regression.errors),
        'success':regression.wasSuccessful(),'user_database_sha256_before':before,'user_database_sha256_after':after,
        'non_image_report_field_differences':differences,'overrides_and_locks_unchanged':True,
        'derived_sn_codes_added':len(sn_backfill),
        'pcb_groups':len(original),'observations':observations,'models':models,'excluded_clipped_layers':clipped,'B1_surface':b1,'A4_fourth_metal':a4,'B4_contours':b4,'E3_near_frame':e3,'E4_annotated_gap':e4,
        'logs_directories':{str(p):p.exists() for p in (Path.home()/'.codex'/'logs',Path(r'D:\AI_Application\codex-home\logs'))},
        'verification_limit':'Windows本机隔离副本及等效缩放测试；不是独立电脑、洁净虚拟机或认证计量验证'}
    (out/'回归与数据保护验证.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'回归测试日志.txt').write_text(stream.getvalue(),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False));assert regression.wasSuccessful(),stream.getvalue()


if __name__=='__main__':main()
