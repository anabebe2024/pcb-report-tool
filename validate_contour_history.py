"""Re-import original development samples into a separate local review library."""
import json,time
from pathlib import Path
from library_store import LibraryStore
from slice_library import import_images


def main(out=None):
    root=Path(__file__).parent
    out=Path(out) if out is not None else root/'数据处理工具/样本评估/20261109_轮廓过滤与标注直读/交付审核'
    source=root/'PCB切片样本图/PCB切片数据_20261019/PCB切片数据_20261019'
    target=out/'历史24张审核库'
    if (target/'data/pcb_library.sqlite').exists():raise ValueError('隔离库已存在，禁止覆盖')
    store=LibraryStore(target,register=False);started=time.perf_counter()
    try:
        files=[p for p in source.rglob('*') if p.suffix.lower() in ('.jpg','.jpeg','.png','.tif','.tiff','.bmp')]
        store.notify_import=lambda *args,**kw:print(args[:4],flush=True)
        result=import_images(store,files)
        summary=dict(files=len(files),elapsed=time.perf_counter()-started,import_result=result)
        (out/'历史24张验证.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
        print('DONE',len(files),'files',len(result['groups']),'groups',len(result['failed']),'failures',flush=True)
        assert len(files)==24
        assert not result['failed'],result['failed']
    finally:store.close()


if __name__=='__main__':main()
