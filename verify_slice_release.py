"""Exercise the shipped CV/OCR runtime with no development environment on PATH."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import argparse

from library_store import LibraryStore,digest,APP_VERSION
from slice_library import IMAGE_KEYS,image_path


def main():
    parser=argparse.ArgumentParser();parser.add_argument('release',nargs='?',type=Path);args=parser.parse_args()
    root=Path(__file__).resolve().parent;release=args.release or root/f'PCB_Report_Tool_Offline_{APP_VERSION}_Full'
    scratch=Path(r'E:\AI_TempFile\pcb_slice_release_test');scratch.mkdir(exist_ok=True)
    report={'executable':APP_VERSION,'network_used':False,'python_on_path':False,'checks':[]}
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        moved=Path(temp)/'relocated';shutil.copytree(release,moved)
        unrelated=Path(temp)/'other';unrelated.mkdir()
        store=LibraryStore(moved,register=False)
        try:
            assert store.conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            files=[];groups=0;stored_images={}
            for row in store.dataset()['rows']:
                for key in IMAGE_KEYS.values():
                    for table in row.get(key,[]):
                        groups+=1
                        stored_images.update({im['file_name']:im for im in table['result']['images']})
                        for name,file in table['files'].items():
                            path=image_path(store,file);assert path.is_file() and digest(path)==file['sha256']
                            files.append((name,path))
            assert groups==8 and len(files)==24
            env={**os.environ,'PATH':str(Path(os.environ['SystemRoot'])/'System32'),'PYTHONPATH':'','PYTHONHOME':'','TEMP':temp,'TMP':temp}
            for ending in ('LS-L10-E1.jpg','Via-B1.jpg','Via-A1.jpg','Via-A4.jpg','Via-C1.jpg','LS-L10-B1.jpg','LS-L10-A4.jpg','LS-L10-B4.jpg','LS-L10-E3.jpg','LS-L10-E4.jpg'):
                name,path=next((n,p) for n,p in files if n.endswith(ending))
                source=unrelated/name;shutil.copy2(path,source);output=unrelated/(ending+'.json')
                result=subprocess.run([str(moved/'PCB_Report_Tool.exe'),'--image-probe',str(source),str(output)],cwd=unrelated,env=env,
                    timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                assert result.returncode==0,(result.returncode,output.read_text(encoding='utf-8') if output.exists() else 'no output')
                data=json.loads(output.read_text(encoding='utf-8'));assert data['calibration']['um_per_pixel'] is not None
                import math
                previous={(item['category'],item['local_index']):item for item in stored_images[name]['items']}
                for item in data['items']:
                    old=previous[(item['category'],item['local_index'])]
                    for field in ('measured','geometry_um'):
                        a,b=item.get(field),old.get(field)
                        assert a is None and b is None or a is not None and b is not None and math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9),(name,field,a,b)
                assert len(data['items'])==(4 if ending.startswith('LS') and ending!='LS-L10-E4.jpg' else 3)
                annotation_found=any(i.get('annotation') for i in data['items'])
                if ending in ('LS-L10-E1.jpg','Via-B1.jpg'):assert annotation_found
                if ending=='Via-C1.jpg':
                    diameter=next(i for i in data['items'] if i['category']=='visible_diameter')
                    cm=diameter['contour_measurement']
                    assert cm['inner_face_evidence']['wall_thickness_masks_used'] is False
                    assert cm['joint_fit']['accepted'] and cm['quality']['joint_pair_coverage']>=.6
                    assert 125<diameter['geometry_um']<145
                if ending=='LS-L10-B1.jpg':
                    first=data['items'][0];c=first['contour_measurement']
                    assert c['version']==4 and c['joint_fit']['accepted'] and c['quality']['no_metal_count']>0
                    assert 65<first['geometry_um']<72
                    assert all(c['validity'][p['index']]=='valid' for p in c['profile'])
                if ending=='LS-L10-A4.jpg':
                    fourth=data['items'][3];c=fourth['contour_measurement']
                    assert c['joint_fit']['accepted'] and c['gap_recovery'] and 60<fourth['geometry_um']<75
                    first=data['items'][0]
                    assert first['method']=='excluded' and not first['acquisition_eligible']
                    assert first['measured'] is None and first['contour_measurement']['profile']==[]
                if ending=='LS-L10-B4.jpg':
                    for item in (data['items'][1],data['items'][3]):
                        c=item['contour_measurement'];assert c['joint_fit']['accepted'] and c['edge_extraction']['material_envelope']
                if ending=='LS-L10-E3.jpg':
                    item=data['items'][3];c=item['contour_measurement']
                    assert item['acquisition_eligible'] and 8<item['geometry_um']<16
                    assert c['edge_extraction']['near_frame_contrast']['complete']
                    assert c['quality']['accepted'] and not c['edge_extraction']['chromatic_support']['enabled']
                if ending=='LS-L10-E4.jpg':
                    item=data['items'][2];c=item['contour_measurement']
                    assert c['joint_fit']['accepted'] and 60<item['geometry_um']<75
                    assert c['quality']['unknown_count']>0 and item['measured']==item['annotated_um']
                    assert c['edge_extraction']['gap_background_evidence']['positions']
                for item in data['items']:
                    c=item['contour_measurement'];assert c['raw_boundaries'] and c['parameters']
                    if c['quality']['accepted']:assert c['representative_px'] is not None
                    assert item['measured']==item['annotated_um'] if item.get('annotation') else True
                report['checks'].append({'file':ending,'items':len(data['items']),'scale':data['calibration']['um_per_pixel'],'ocr_annotation_found':annotation_found,
                    'first_geometry_um':data['items'][0]['geometry_um']})
            output=unrelated/'statistics.json'
            result=subprocess.run([str(moved/'PCB_Report_Tool.exe'),'--statistics-probe',str(moved),str(output)],cwd=unrelated,env=env,
                timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            assert result.returncode==0
            stats=json.loads(output.read_text(encoding='utf-8'))
            assert stats['reports']==81 and stats['sn_nonempty']==80
            assert len(stats['checks'])==22 and any(c['count'] for c in stats['checks'] if c['kind']=='image_via')
            assert stats['unit_conversion']=={'um':'25.4','mm':'0.0254','cm':'0.00254','mil':'1','inch':'0.001'}
            report.update(original_images_verified=len(files),groups_verified=groups,sqlite_integrity='ok',statistics_probe=stats)
        finally:store.close()
    output=root/'数据处理工具'/'稳健测量验证'/APP_VERSION/'冻结程序迁移验证.json'
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
