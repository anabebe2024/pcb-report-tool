"""Open an existing isolated review library with the current, unpackaged source."""
import argparse
from pathlib import Path
import pcb_report_app as gui


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--store',type=Path,required=True);args=parser.parse_args()
    root=args.store.resolve()
    if not (root/'data/pcb_library.sqlite').is_file():parser.error('审核数据库不存在；不会自动建立或导入工作库')
    working=Path(__file__).parent/'数据处理工具'
    if root==working.resolve():parser.error('开发审核入口不允许打开用户工作库')
    gui.dataset_path=lambda:root/gui.DATASET_NAME
    app=gui.PcbReportApp();app.title(gui.APP_TITLE+' · 开发审核（独立库）')
    sns={r[0] for r in app.store.conn.execute("SELECT json_extract(data,'$.sn_code') FROM reports WHERE deleted IS NULL AND (json_array_length(data,'$.image_stack_tables')>0 OR json_array_length(data,'$.image_via_tables')>0)") if r[0]}
    for view in ('image_via','image_stack'):
        app._switch_view(view);app.filters['sn_code']=set(sns);app._apply_filters()
    app.mainloop()


if __name__=='__main__':main()
