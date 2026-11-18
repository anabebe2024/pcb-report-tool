"""Document the real resampling UI and prepare an isolated portable validation store."""
import html,json,shutil,sqlite3,time
from pathlib import Path
from unittest.mock import patch
from PIL import Image,ImageDraw
import pcb_report_app as gui
from slice_ui import SliceReview
from slice_library import get_table
from build_visual_manual import capture_window,font_for,wrap_lines

ROOT=Path(__file__).parent
OUT=ROOT/'数据处理工具/样本评估/20261108_v15.8.1验证'
STORE=OUT/'审核库'
TEMPSTORE=Path('E:/AI_TempFile/pcb_v1581_validation')


def main():
    assert (OUT/'运行验证.json').is_file(),'先完成53组整组复测'
    with patch.object(gui,'dataset_path',return_value=STORE/gui.DATASET_NAME):app=gui.PcbReportApp()
    errors=[];app.report_callback_exception=lambda typ,exc,tb:errors.append(str(exc))
    def settle():
        end=time.perf_counter()+.7
        while time.perf_counter()<end:app.update();time.sleep(.01)
    captures=[]
    try:
        app.deiconify();app.geometry('1440x900+10+10');settle()
        rid,raw=app.store.conn.execute("SELECT r.id,json_remove(t.value,'$.history') FROM reports r,json_each(r.data,'$.image_stack_tables') t WHERE json_extract(r.data,'$.sn_code')=? AND json_extract(t.value,'$.result.letter')='B'",('GC202609-3093',)).fetchone()
        table=json.loads(raw);review=SliceReview(app,rid,'image_stack',table)
        review.choice.current(next(i for i,im in enumerate(table['result']['images']) if im['file_name'].endswith('B2.jpg')))
        review.load();review.reset_layout();settle()
        index=next(i for i,item in enumerate(review.image['items']) if item['category']=='metal' and item.get('layer_number')==7)
        item=review.image['items'][index];sampling=item['contour_measurement']['resampling']
        assert sampling['published'] and sampling['selected_round']==2,item['warnings']
        assert 65<item['geometry_um']<75
        review.tree.selection_set(str(index));review.select_measurement();settle()
        for name,choice in [('最终有效区域代表厚度','最终结果'),('第一轮原始候选对照','第1轮'),('第二轮重采样轮廓','第2轮')]:
            review.sampling_round.set(choice);review._sampling_changed();settle()
            filename=name+'.png';capture_window(review.win).save(OUT/filename);captures.append((name,filename))
        app.theme_manager.set_preferences(theme='dark',reduce_motion=True,high_contrast=True)
        review.win.geometry('1000x680+20+20');settle()
        capture_window(review.win).save(OUT/'深色增强对比窄窗口.png')
        review.close();app.theme_manager.set_preferences(theme='light',reduce_motion=False,high_contrast=False);settle()
        assert not errors,errors
        (OUT/'采样界面验证.json').write_text(json.dumps(dict(ui_errors=errors,geometry_um=item['geometry_um'],selected_round=2,
            original_scan_coverage=sampling['attempts'][1]['original_scan_coverage'],physical_high_dpi_verified=False),ensure_ascii=False,indent=2),encoding='utf-8')
    finally:app.destroy()
    manual=ROOT/'数据处理工具/用户手册';pictures=manual/'images'
    entries=[];pages=[]
    texts=[
        '图片金属层首次测量失败时，最多追加两轮重采样。此处显示最终采用的第二轮结果：有效区域代表厚度，不能代表已排除区域。原标注优先、人工修改和锁定规则不变。旧库不会自动重算，请主动点击“重新识别本组”应用新算法。',
        '选中测量行，在顶部下拉框选择“第1轮”，可对照原始失败轮廓。切换仅改变图片叠加和诊断显示，不修改表格值。疑似真实台阶、楔形或非平行时，不通过缩区强行生成等厚结果。',
        '选择“第2轮”查看保留区域。绿色/主题选色轮廓及诊断随轮次切换，未采样位置不补线。有效点覆盖始终以首次完整扫描长度为分母，至少60%；最多三轮，仍失败则保留候选及空值。升级时保留data、library、backups，完整资料包请在新目录解压。']
    for n,((title,filename),text) in enumerate(zip(captures,texts),1):
        target='v1581_'+str(n)+'.png';shutil.copy2(OUT/filename,pictures/target)
        entries.append(f'<section><h2>{html.escape(title)}</h2><p>{html.escape(text)}</p><img src="images/{target}"></section>')
        page=Image.new('RGB',(1654,2339),'white');draw=ImageDraw.Draw(page)
        draw.text((80,70),'PCB工具 v15.8.1 更新操作说明',font=font_for(40,True),fill='#202124')
        y=160
        for line in wrap_lines(title+'。'+text,font_for(28),1490):draw.text((80,y),line,font=font_for(28),fill='#202124');y+=48
        shot=Image.open(OUT/filename).convert('RGB');shot.thumbnail((1490,2100-y));page.paste(shot,(80,y+24))
        draw.text((80,2250),f'此软件仅供仿真与PCB设计团队使用。 {n}/3',font=font_for(23),fill='#59616c');pages.append(page)
    (manual/'v15.8.1更新说明.html').write_text('<!doctype html><meta charset="utf-8"><title>v15.8.1更新操作说明</title><style>body{font:16px Microsoft YaHei,sans-serif;max-width:1200px;margin:30px auto;line-height:1.8}img{max-width:100%}section{margin:32px 0}</style><h1>v15.8.1 三轮采样操作说明</h1>'+''.join(entries),encoding='utf-8')
    pages[0].save(manual/'v15.8.1更新说明.pdf',save_all=True,append_images=pages[1:],resolution=200)
    index=manual/'index.html';content=index.read_text(encoding='utf-8')
    link='<p><strong>当前小版本v15.8.1：</strong><a href="v15.8.1更新说明.html">三轮采样图文说明</a> · <a href="v15.8.1更新说明.pdf">更新说明PDF</a>。以下通用功能章节沿用v15.8手册。</p>'
    if link not in content:content=content.replace('</h1>','</h1>'+link,1);index.write_text(content,encoding='utf-8')
    assert not TEMPSTORE.exists(),'隔离发布快照已存在，不覆盖'
    (TEMPSTORE/'data').mkdir(parents=True)
    with sqlite3.connect((STORE/'data/pcb_library.sqlite').as_uri()+'?mode=ro',uri=True) as source,sqlite3.connect(TEMPSTORE/'data/pcb_library.sqlite') as dest:source.backup(dest)
    shutil.copytree(STORE/'library',TEMPSTORE/'library')
    shutil.copy2(ROOT/'v15.8.1_自动测试.txt',OUT/'自动回归314项.txt')
    print('READY',TEMPSTORE,flush=True)


if __name__=='__main__':main()
