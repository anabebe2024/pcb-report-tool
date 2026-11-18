"""Validate the frozen worker protocol without external Python/OCR paths."""
import json,os,shutil,subprocess
from unittest.mock import patch
from pathlib import Path
from prepare_concurrency_validation import ROOT,OUT


def main():
    folder=Path('E:/AI_TempFile/pcb_v1586_worker_acceptance')
    if folder.exists():raise FileExistsError(folder)
    folder.mkdir();app=folder/'software'
    shutil.copytree(ROOT/'PCB_Report_Tool_Offline_v15.8.6_Empty',app)
    source=next((ROOT/'PCB切片样本图/PCB切片数据_20261019/PCB切片数据_20261019').glob('*Via-C1.jpg'))
    original=folder/source.name;shutil.copy2(source,original)
    env=dict(os.environ,TEMP=str(folder),TMP=str(folder),PATH=r'C:\Windows\System32;C:\Windows',PYTHONPATH='',TESSERACT_CMD='',PYTHONDONTWRITEBYTECODE='1')
    results=[]
    for threads in (1,2):
        request=folder/f'in{threads}.json';output=folder/f'out{threads}.json'
        request.write_text(json.dumps(dict(kind='group',paths=[str(original)],guides={},threads=threads)),encoding='utf8')
        done=subprocess.run([str(app/'PCB_Report_Tool.exe'),'--vision-job',str(request),str(output)],cwd=folder,env=env,timeout=90,capture_output=True)
        assert done.returncode==0,(done.returncode,done.stderr)
        data=json.loads(output.read_text(encoding='utf8'));assert 'result' in data,data
        items=data['result']['images'][0]['items'];assert len(items)==3
        results.append(data)
    assert results[0]['result']==results[1]['result']
    import image_compute
    with patch.object(image_compute.sys,'frozen',True,create=True),patch.object(image_compute.sys,'executable',str(app/'PCB_Report_Tool.exe')),patch.dict(os.environ,env,clear=True):
        dispatched=image_compute.compute('group',[original],profile='low')
    assert dispatched==results[0]['result']
    workspace=app/'data/.work/pcb_image_compute';assert workspace.is_dir() and not list(workspace.iterdir())
    value=dict(frozen_worker_passed=True,external_python_and_ocr_paths_removed=True,one_and_two_threads_equal=True,
               frozen_dispatch_branch_passed=True,portable_work_directory_cleaned=True,
               items=3,worker_runtime=[v['runtime'] for v in results],physical_other_pc_test=False)
    (OUT/'冻结计算进程验证.json').write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8');print(value,flush=True)


if __name__=='__main__':main()
