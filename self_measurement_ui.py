"""Cropped workbench; background workers never access Tk widgets."""
import copy,queue,threading,math
import tkinter as tk
from tkinter import ttk,messagebox,simpledialog
from PIL import ImageTk
from ui_design_system import command_button,ScrollableFrame,clamp_window,flow_layout,wheel_units
from measurement_units import length_text,SYMBOLS,scalar_um
from self_measurement import distance,parallel,save_measurement,draw_evidence


def automatic(path,image,kind,roi,category,exclusions,config=None,scale=None,profile='auto'):
    from image_compute import compute
    return compute('measurement',[path],dict(image=image,kind=kind,roi=roi,category=category,exclusions=exclusions,config=config,scale=scale),profile)


class MeasurementWorkbench:
    def __init__(self,review,roi,cid=None):
        self.review=review;self.app=review.app;self.cid=cid;self.image=review.image
        self.roi=list(map(int,roi));self.scale=self.image['calibration'].get('um_per_pixel');self.mode=tk.StringVar(value='auto')
        calibration=review.guides.get(self.image['file_name'],{}).get('calibration')
        if calibration:
            self.scale=calibration[4]/math.dist(calibration[:2],calibration[2:4]);self.calibration_points=[calibration[:2],calibration[2:4]]
        self.points=[];self.lines=[];self.result=None;self.items=[];self.exclusions=[];self.zoom=1.;self.closed=False;self.busy=False;self.queue=queue.Queue();self.job=None
        self.win=tk.Toplevel(review.win);self.win.title('自定义测量工作台');clamp_window(self.win,1100,760)
        self.win.measurement_workbench=self
        header=ScrollableFrame(self.win,height=120);header.pack(fill='x');bar=header.body
        self.target=tk.StringVar(value='Metal-1' if review.kind=='image_stack' else 'left_wall')
        self.target_control=ttk.Combobox(bar,textvariable=self.target,values=['Metal-1','Dielectric-1','SolderMask-Top','SolderMask-Bottom'] if review.kind=='image_stack' else ['left_wall','right_wall','visible_diameter'],width=24)
        self.target_control.pack(side='left');self.choice=ttk.Combobox(bar,state='readonly',width=25);self.choice.pack(side='left')
        ttk.Label(bar,text='测点说明（可选）').pack(side='left')
        self.point_label=tk.StringVar();self.point_entry=ttk.Entry(bar,textvariable=self.point_label,width=24);self.point_entry.pack(side='left')
        self.point_label.set('')
        self.choice.bind('<<ComboboxSelected>>',lambda e:self.choose())
        self.controls=[self.target_control,self.choice,self.point_entry]
        for value,label in [('auto','自动轮廓测量'),('points','两点测量'),('parallel','平行线测量'),('exclude','排除轮廓区域')]:
            button=ttk.Radiobutton(bar,text=label,variable=self.mode,value=value,command=self.reset);button.pack(side='left');self.controls.append(button)
        for label,action in [('开始自动测量',self.run),('撤销/重画',self.undo),('校准',self.calibrate),('恢复默认视图',self.fit),('保存到审查草稿',self.save),('取消',self.close)]:
            button=command_button(bar,label,action,primary=label=='保存到审查草稿');button.pack(side='left');self.controls.append(button)
        widgets=bar.winfo_children()
        for widget in widgets:widget.pack_forget()
        bar.bind('<Configure>',lambda e:flow_layout(bar,widgets));flow_layout(bar,widgets)
        body=ttk.Frame(self.win);body.pack(fill='both',expand=True);body.columnconfigure(0,weight=1);body.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(body,highlightthickness=0);self.canvas.grid(row=0,column=0,sticky='nsew')
        sx=ttk.Scrollbar(body,orient='horizontal',command=self.canvas.xview);sx.grid(row=1,column=0,sticky='ew')
        sy=ttk.Scrollbar(body,command=self.canvas.yview);sy.grid(row=0,column=1,sticky='ns');self.canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        self.status=tk.StringVar(value='指定目标；自动检测后请选择一个区域。无校准时仅记录像素。')
        ttk.Label(self.win,textvariable=self.status,wraplength=950,padding=8).pack(fill='x')
        self.crop=review.original.crop(self.roi)
        self.canvas.bind('<Button-1>',self.click);self.canvas.bind('<Double-Button-1>',self.double);self.canvas.bind('<Motion>',self.motion)
        self.canvas.bind('<Button-2>',lambda e:self.canvas.scan_mark(e.x,e.y));self.canvas.bind('<B2-Motion>',lambda e:self.canvas.scan_dragto(e.x,e.y,gain=1))
        self.canvas.bind('<MouseWheel>',self.wheel);self.win.bind('<Escape>',lambda e:self.close());self.win.protocol('WM_DELETE_WINDOW',self.close)
        self.win.bind('<Destroy>',lambda e:self.close() if e.widget==self.win else None)
        if cid:
            payload=review.candidate_draft.row(cid).get('custom_measurement')
            row=review.candidate_draft.row(cid)
            self.target.set(row.get('category') if review.kind=='image_via' else row.get('layer',self.target.get()))
            if review.kind=='image_via':self.point_label.set(row.get('layer',''))
            if payload:
                self.scale=payload.get('scale');self.mode.set(payload['mode']);self.points=copy.deepcopy(payload.get('points',[]));self.lines=copy.deepcopy(payload.get('lines',[]));self.result=copy.deepcopy(payload)
                if payload.get('calibration_points'):self.calibration_points=copy.deepcopy(payload['calibration_points'])
        self.app.theme_manager.decorate(self.win);self.win.refresh_design_theme=self.paint
        self.win.after_idle(self.fit)

    def category(self):
        if self.review.kind=='image_via':
            if self.target.get() not in ('left_wall','right_wall','visible_diameter'):raise ValueError('请选择孔壁或孔径目标')
            return self.target.get()
        from measurement_structure import layer_fields
        return layer_fields(self.target.get())['category']

    def fit(self):
        if self.closed:return
        if self.canvas.winfo_width()<50 or self.canvas.winfo_height()<50:
            self._fit_job=self.win.after(60,self.fit);return
        self.zoom=max(.05,min(self.canvas.winfo_width()/self.crop.width,self.canvas.winfo_height()/self.crop.height));self.paint()

    def paint(self):
        if self.closed:return
        if self.result and not self.busy:
            pixels=self.result['pixels'];scale=self.result.get('scale');unit=getattr(self.app,'length_unit','um')
            shown=f"{length_text(pixels*scale,'um',unit)} {SYMBOLS[unit]}" if scale else f'{pixels:.3f} px（未校准）'
            self.status.set('测量：'+shown+('；仅候选，保存需明确人工确认' if self.result.get('candidate') else ''))
        import measurement_ui as views
        self.canvas.delete('all');size=(max(1,int(self.crop.width*self.zoom)),max(1,int(self.crop.height*self.zoom)))
        if size!=getattr(self,'_photo_size',None):
            self.photo=ImageTk.PhotoImage(self.crop.resize(size));self._photo_size=size
        self.canvas.create_image(0,0,image=self.photo,anchor='nw');self.canvas.configure(scrollregion=(0,0,self.crop.width*self.zoom,self.crop.height*self.zoom))
        for line in self.lines:self.canvas.create_line(*[(v-self.roi[n%2])*self.zoom for n,v in enumerate(sum(line,[]) if isinstance(line[0],list) else line)],fill=views.G.CURVE,width=2)
        for p in self.points:
            x,y=(p[0]-self.roi[0])*self.zoom,(p[1]-self.roi[1])*self.zoom
            self.canvas.create_oval(x-3,y-3,x+3,y+3,outline=views.G.SELECT_OUTLINE,width=2)
        if self.result and self.result.get('evidence'):
            # The canvas is local; translate copied evidence, never stored coordinates.
            row=local_evidence({**self.result,'target':self.target.get()},self.roi);draw_evidence(self.canvas,row,self.zoom,dict(labels=True,lines=True,contours=True))
        for box in self.exclusions:self.canvas.create_rectangle(*[(v-self.roi[n%2])*self.zoom for n,v in enumerate(box)],outline=views.G.DANGER,dash=(3,3))

    def point(self,event):
        return [max(self.roi[0],min(self.roi[2],self.canvas.canvasx(event.x)/self.zoom+self.roi[0])),max(self.roi[1],min(self.roi[3],self.canvas.canvasy(event.y)/self.zoom+self.roi[1]))]

    def reset(self):self.points=[];self.lines=[];self.result=None;self.paint()

    def undo(self):
        if self.mode.get()=='exclude' and self.exclusions:self.exclusions.pop()
        self.reset()

    def click(self,event):
        if self.busy:return
        mode=self.mode.get();p=self.point(event)
        if mode=='auto':return
        if mode=='parallel' and len(self.points)>=2:return
        if mode=='points' and len(self.points)>=2:self.reset()
        self.points.append(p)
        if mode=='exclude' and len(self.points)==2:
            a,b=self.points;self.exclusions.append([min(a[0],b[0]),min(a[1],b[1]),max(a[0],b[0]),max(a[1],b[1])]);self.reset();return
        if mode=='points' and len(self.points)==2:
            try:self.finish(distance(self.points),[copy.deepcopy(self.points)])
            except ValueError as exc:self.status.set(str(exc))
        self.paint()

    def motion(self,event):
        if self.mode.get()=='parallel' and len(self.points)==2 and self.result is None:
            try:
                _,a,b=parallel(self.points+[self.point(event)]);self.lines=[a,b];self.paint()
            except ValueError:self.status.set('第一条线的两点不能重合')

    def double(self,event):
        if self.mode.get()!='parallel' or len(self.points)!=2:return
        try:
            pixels,a,b=parallel(self.points+[self.point(event)]);self.finish(pixels,[a,b]);self.paint()
        except ValueError as exc:self.status.set(str(exc))

    def finish(self,pixels,lines,evidence=None):
        self.lines=lines;self.result=dict(mode=self.mode.get(),pixels=pixels,points=copy.deepcopy(self.points),lines=copy.deepcopy(lines),roi=self.roi,scale=self.scale,evidence=evidence)
        unit=getattr(self.app,'length_unit','um');self.status.set(f"测量：{length_text(pixels*self.scale,'um',unit)} {SYMBOLS[unit]}" if self.scale else f'测量：{pixels:.3f} px；没有物理校准，不进入尺寸统计')

    def calibrate(self):
        if len(self.points)!=2:messagebox.showinfo('校准','切换两点测量，先点击完整标尺的两端。',parent=self.win);return
        text=simpledialog.askstring('校准','标尺实际长度（含单位，例如200um、0.2mm）：',parent=self.win)
        if text is None:return
        value=scalar_um(text,'')
        try:
            if value is None or value<=0:raise ValueError('请输入明确单位和正长度')
            self.scale=value/distance(self.points);self.calibration_points=copy.deepcopy(self.points);self.reset();self.status.set('本次测量校准已设置；请重新测量目标')
        except ValueError as exc:messagebox.showwarning('校准无效',str(exc),parent=self.win)

    def run(self):
        if self.busy:return
        try:category=self.category()
        except ValueError as exc:messagebox.showwarning('目标无效',str(exc),parent=self.win);return
        self.mode.set('auto');self.reset();self.busy=True
        for button in self.controls:button.configure(state='disabled')
        from slice_library import image_path
        path=image_path(self.app.store,self.review.table['files'][self.image['file_name']])
        image={**self.image,'items':[{k:item[k] for k in ('category','layer_number','center') if k in item} for item in self.image['items']]}
        image={k:image[k] for k in ('image_id','file_name','width','height','calibration','items')}
        roi=list(self.roi);exclusions=copy.deepcopy(self.exclusions);scale=self.scale;kind=self.review.kind
        profile=self.app.store.get_state('view',{}).get('performance',{}).get('mode','auto')
        from sampling_policy import image_guides
        config=image_guides(self.review.guides,self.image['file_name'])['measurement_parameters']
        import gc
        gc.collect()
        output=self.queue
        def worker():
            try:output.put((automatic(path,image,kind,roi,category,exclusions,config,scale,profile=profile),None))
            except Exception as exc:output.put((None,str(exc)))
        threading.Thread(target=worker,daemon=True).start();self.status.set('正在后台提取轮廓；关闭窗口会放弃本次返回结果。')
        self.job=self.win.after(80,self.poll)

    def poll(self):
        self.job=None
        try:items,error=self.queue.get_nowait()
        except queue.Empty:
            if not self.closed:self.job=self.win.after(80,self.poll)
            return
        self.busy=False
        for button in self.controls:button.configure(state='normal')
        self.choice.configure(state='readonly')
        if error:self.status.set('自动测量失败：'+error);return
        self.items=items;self.choice.configure(values=[f"区域{i+1} · {item.get('method','')}" for i,item in enumerate(items)])
        if not items:self.status.set('未取得可靠材料区域；可扩大选区或使用手动方式。');return
        if len(items)==1:self.choice.current(0);self.choose()
        else:self.status.set('检测到多个区域，请在下拉框中选择一个，禁止合并多层测厚。')

    def choose(self):
        index=self.choice.current()
        if not 0<=index<len(self.items):return
        item=self.items[index]
        from measurement_decision import for_item
        decision=for_item(item,{'um_per_pixel':self.scale})
        value=decision.get('value') if decision['status']=='accepted' else decision.get('recommended_value')
        pixels=(value/self.scale if self.scale and value is not None and decision.get('unit')=='um' else value)
        if pixels is None:self.result=None;self.status.set('当前区域没有可用推荐值；请使用手动测量。');return
        self.finish(pixels,[],copy.deepcopy(item));self.result.update(candidate=decision['status']!='accepted',geometry_um=item.get('geometry_um') if decision['status']=='accepted' else None)
        if self.result['candidate']:self.status.set(self.status.get()+'；仅候选，保存需明确人工确认')
        self.paint()

    def save(self):
        if self.busy or not self.result:messagebox.showinfo('尚无结果','请先完成一次测量。',parent=self.win);return
        if self.result.get('candidate') and not messagebox.askyesno('确认候选','自动质量检查未通过。明确将推荐值作为人工确认值保存？',parent=self.win):return
        payload=copy.deepcopy(self.result)
        try:
            if payload['mode']=='auto' and (payload.get('evidence') or {}).get('category')!=self.category():
                raise ValueError('目标材料类别已改变，请重新执行自动测量')
            payload.update(target=self.target.get(),category=self.category(),point_label=self.point_label.get().strip(),scale=self.scale,exclusions=self.exclusions,
                calibration_source='manual_two_point' if hasattr(self,'calibration_points') else self.image['calibration'].get('source',''),calibration_points=getattr(self,'calibration_points',None))
            cid=save_measurement(self.review.candidate_draft,self.image,payload,self.cid)
        except ValueError as exc:messagebox.showwarning('未保存',str(exc),parent=self.win);return
        self.review.active_candidate=cid;self.review.candidate_panel.refresh();self.review.candidate_panel.tree.selection_set(cid);self.review.paint();self.close()
    def wheel(self,event):
        if event.state&4:
            x,y=self.canvas.canvasx(event.x)/self.zoom,self.canvas.canvasy(event.y)/self.zoom
            self.zoom=max(.05,min(8,self.zoom*(1.15 if event.delta>0 else 1/1.15)));self.paint();self.canvas.update_idletasks()
            self.canvas.xview_moveto((x*self.zoom-event.x)/(self.crop.width*self.zoom));self.canvas.yview_moveto((y*self.zoom-event.y)/(self.crop.height*self.zoom))
        else:(self.canvas.xview_scroll if event.state&1 else self.canvas.yview_scroll)(-wheel_units(event),'units')
        return 'break'

    def close(self):
        if self.closed:return
        self.closed=True
        if self.job:self.win.after_cancel(self.job)
        if getattr(self,'_fit_job',None):self.win.after_cancel(self._fit_job)
        self.win.destroy()


def local_evidence(payload,roi):
    evidence=copy.deepcopy(payload['evidence']);contour=evidence.get('contour_measurement',{})
    for key in ('raw_boundaries','processed_boundaries'):
        contour[key]=[[[p[0]-roi[0],p[1]-roi[1]] if p and None not in p else None for p in edge] for edge in contour.get(key,[])]
    for fit in [contour.get('joint_fit',{})]+contour.get('segments',[]):
        fit['fit_lines']=[[v-roi[n%2] for n,v in enumerate(line)] for line in fit.get('fit_lines',[])]
    center=evidence.get('center',[roi[0],roi[1]]);evidence['center']=[center[0]-roi[0],center[1]-roi[1]]
    return dict(layer=payload.get('target','测量区域'),custom_measurement={'evidence':evidence})
