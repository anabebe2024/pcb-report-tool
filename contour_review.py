"""Opaque, theme-aware profile/distribution plots for one image observation."""
import math
import tkinter as tk
from tkinter import ttk,messagebox
import measurement_ui as views
from contour_metrology import parameters,DEFAULTS,modules
from ui_design_system import command_button,TABLE_FONT,BODY_FONT,ScrollableFrame,clamp_window
from measurement_units import convert,SYMBOLS,format_value


class ContourPlots(ScrollableFrame):
    def __init__(self,parent,normal,unit_getter=None):
        super().__init__(parent);self.item=None;self.scale=None;self.normal=normal;self.unit_getter=unit_getter or (lambda:'um')
        self.headline=tk.StringVar()
        ttk.Label(self.body,textvariable=self.headline,style='Section.TLabel',padding=(8,12,8,4)).pack(fill='x')
        self.summary=tk.StringVar()
        self.details_visible=False
        self.details_button=command_button(self.body,'展开质量指标与诊断',self.toggle_details)
        self.details_button.pack(anchor='w',padx=8,pady=4)
        self.summary_label=ttk.Label(self.body,textvariable=self.summary,style='Muted.TLabel',wraplength=400,padding=8);self.summary_label.pack(fill='x')
        self.summary_label.pack_forget()
        self.body.bind('<Configure>',lambda e:self.summary_label.configure(wraplength=max(220,e.width-12)),add='+')
        self.plot_canvas=tk.Canvas(self.body,highlightthickness=0,height=380,width=260);self.plot_canvas.pack(fill='both',expand=True)
        self.canvas=self.plot_canvas
        self.plot_canvas.bind('<Configure>',lambda e:self.draw())
        self.normal.trace_add('write',lambda *_:self.draw())

    def toggle_details(self):
        self.details_visible=not self.details_visible
        if self.details_visible:self.summary_label.pack(fill='x',before=self.plot_canvas)
        else:self.summary_label.pack_forget()
        self.details_button.configure(text='收起质量指标与诊断' if self.details_visible else '展开质量指标与诊断')

    def select(self,item,scale):
        self.item=item;self.scale=scale;self.draw()

    def draw(self):
        c=self.plot_canvas;c.delete('all');g=views.G;c.configure(bg=g.GLASS_BG)
        item=self.item or {};result=item.get('contour_measurement')
        from image_materials import layer_name
        self.headline.set(layer_name(item) if item else '选择测量项')
        if item.get('annotation_only') and not result:
            value=item.get('measured')
            chosen=self.unit_getter()
            self.headline.set(layer_name(item)+' · '+(format_value(convert(value,'um',chosen),chosen)+' '+SYMBOLS[chosen] if value is not None else '标注未获得可靠数值'))
            self.summary.set('整图只读标注：未执行几何测厚。\n'+item.get('annotation_status','')+'\n'+'；'.join(item.get('warnings',[])))
            return
        if not item.get('acquisition_eligible',True):
            self.summary.set(item.get('acquisition_status','拍摄不全，已排除：法向边界被原图截断。')+'\n不生成自动厚度或分布；请查看同层其他完整观测。\n'+'；'.join(item.get('warnings',[])));return
        if not result:
            self.summary.set('旧版未计算轮廓，或当前选择为人工测量。重新识别本组后生成新版结果。')
            return
        stats=result['statistics'];chosen=self.unit_getter();unit=SYMBOLS[chosen] if self.scale else 'px'
        factor=self.scale*float(convert(1,'um',chosen)) if self.scale else 1.
        size_text=lambda value:format_value(value,chosen) if self.scale else f'{value:.3f}'
        fmt=lambda key:size_text(stats[key]*factor)
        value=result.get('representative_px')
        decision=result.get('decision',{})
        recommended=decision.get('recommended_value')
        self.headline.set(layer_name(item)+' · '+(size_text(value*factor)+' '+unit if value is not None else
            size_text(recommended*factor)+' '+unit+('（自动候选；主值已人工确认）' if item.get('user_confirmation') else '（仅候选）') if recommended is not None else '无可用推荐值'))
        if not stats:
            from measurement_decision import describe
            self.summary.set('未形成通过检查的法向厚度曲线；不将缺失位置作为零厚度。\n'+describe(decision));return
        q=result['quality'];name={'parallel':'平行拟合','variable':'变厚度均值','candidate':'仅候选'}[result['model']]
        self.summary.set(f"{name} · 测点 {stats['count']}（不是独立试样数）\n均值 {fmt('mean_px')} / 中位数 {fmt('median_px')} / 标准差 {fmt('std_px')} {unit}\n"
            f"法向P5 {fmt('p5_px')} / P95 {fmt('p95_px')} · 法向极值 {fmt('min_px')} ~ {fmt('max_px')} {unit}\n"
            f"法向覆盖率 {q['valid_normal_fraction']:.1%} · 联合配对覆盖率 {q.get('joint_pair_coverage',q['accepted_segment_coverage']):.1%} · 低权重点 {q['low_weight_count']}\n分位数不是置信区间")
        if result.get('joint_fit'):
            from measurement_decision import describe
            explanation=(('本轮已通过'+('变厚度模型；平行模型不适用' if result['model']=='variable' else '平行模型'))
                         if decision.get('status')=='accepted' else '未自动采用：'+describe(decision)) if decision else '；'.join(result['joint_fit']['reasons'])
            self.summary.set(self.summary.get()+f"\n有效点 {q['effective_pair_count']} / 应识别点 {q['eligible_pair_count']} · 缺口 {q['no_metal_count']} · 排除 {q['excluded_count']} · 识别不足 {q['unknown_count']}\n参考线可跨断口显示；缺口内没有实测点。"+
                             explanation)
        sampling=result.get('resampling',{})
        if sampling:
            number=item.get('review_sampling_round',sampling['selected_round'])
            attempt=next(a for a in sampling['attempts'] if a['round']==number)
            self.summary.set(self.summary.get()+f"\n采样第{number}轮 / 共{len(sampling['attempts'])}轮；原始扫描覆盖 {attempt['original_scan_coverage']:.1%}；"+
                ('本轮通过' if attempt['accepted'] else '本轮未发布')+
                (f"；最终采用第{sampling['selected_round']}轮，有效区域代表厚度，不代表排除区域" if sampling.get('published') else f"；推荐候选来自第{sampling['selected_round']}轮，尚未确认为有效值"))
        axis_stats=result.get('axis_statistics',{})
        if axis_stats:self.summary.set(self.summary.get()+f" · 原始轴向极值 {size_text(axis_stats['min_px']*factor)} ~ {size_text(axis_stats['max_px']*factor)} {unit}")
        width,height=max(c.winfo_width(),240),max(c.winfo_height(),180)
        if width>=680:boxes=[(52,28,width*.53-28,height-45),(width*.53+45,28,width-34,height-45)]
        else:boxes=[(52,26,width-34,height*.5-28),(52,height*.5+24,width-34,height-35)]
        profiles=result['profile'];values=[s['thickness_px']*factor for s in profiles]
        positions=[s['position_px'] for s in profiles]
        vmin,vmax=min(values),max(values);pad=max((vmax-vmin)*.08,.5*factor);vmin=max(0,vmin-pad);vmax+=pad
        def axes(box,xmin,xmax,ymin,ymax,title,dimensional='y'):
            l,t,r,b=box;c.create_text(l,t-13,text=title,anchor='w',fill=g.TEXT,font=TABLE_FONT)
            for k in range(5):
                yy=t+(b-t)*k/4;c.create_line(l,yy,r,yy,fill=g.GRID_LIGHT)
                value=ymax-(ymax-ymin)*k/4
                c.create_text(l-5,yy,text=size_text(value) if dimensional=='y' else f'{value:.1f}',anchor='e',fill=g.MUTED_TEXT,font=TABLE_FONT)
                xx=l+(r-l)*k/4;c.create_line(xx,t,xx,b,fill=g.GRID_LIGHT)
                value=xmin+(xmax-xmin)*k/4
                c.create_text(xx,b+12,text=size_text(value) if dimensional=='x' else f'{value:.1f}',fill=g.MUTED_TEXT,font=TABLE_FONT)
            c.create_line(l,t,l,b,r,b,fill=g.GRID)
            return lambda x,y:(l+(r-l)*(x-xmin)/max(xmax-xmin,1e-9),b-(b-t)*(y-ymin)/max(ymax-ymin,1e-9))
        dimension='孔径' if item.get('category')=='visible_diameter' else '厚度'
        project=axes(boxes[0],min(positions),max(positions),vmin,vmax,dimension+'('+unit+') / 原图位置(px)')
        previous=None;path=[];step=max(1,len(profiles)//1500)
        for s in profiles[::step]:
            xy=project(s['position_px'],s['thickness_px']*factor)
            if previous is not None and previous!=s['segment']:
                if len(path)>=4:c.create_line(*path,fill=g.SELECT_OUTLINE)
                path=[]
            path.extend(xy)
            if s['weight']<1:c.create_oval(xy[0]-2,xy[1]-2,xy[0]+2,xy[1]+2,outline=g.DANGER)
            previous=s['segment']
        if len(path)>=4:c.create_line(*path,fill=g.SELECT_OUTLINE)
        rep=result['representative_px']
        if rep is not None:
            c.create_line(*project(min(positions),rep*factor),*project(max(positions),rep*factor),fill=g.CURVE,dash=(5,3))
        _,np=modules();counts,edges=np.histogram([s['thickness_px'] for s in profiles],bins=min(30,max(6,int(math.sqrt(len(values))))))
        edges=edges*factor
        ymax=max(1,int(counts.max())*1.12);p=axes(boxes[1],float(edges[0]),float(edges[-1]),0,ymax,dimension+'分布 / '+unit,'x')
        for count,a,b in zip(counts,edges,edges[1:]):
            c.create_rectangle(*p(float(a),0),*p(float(b),int(count)),fill=g.BAR_BG,outline=g.SELECT_OUTLINE)
        if self.normal.get() and stats['std_px']>0:
            mean=stats['mean_px']*factor;std=stats['std_px']*factor;points=[]
            for x in np.linspace(edges[0],edges[-1],180):
                y=len(values)*(edges[1]-edges[0])*math.exp(-.5*((x-mean)/std)**2)/(std*math.sqrt(2*math.pi))
                points.extend(p(float(x),min(y,ymax)))
            c.create_line(*points,fill=g.CURVE,width=2)


def edit_parameters(review):
    values=parameters(review.guides.get('measurement_parameters'))
    win=tk.Toplevel(review.win);win.title('轮廓测量参数');win.transient(review.win)
    clamp_window(win,680,680,(420,320))
    holder=ScrollableFrame(win);holder.pack(fill='both',expand=True);form=holder.body
    from sampling_policy import image_guides,final_fraction
    inherited=review.app.store.get_state('image_sampling',{}).get(review.rid,{})
    review.guides['parent_sampling']=inherited
    current=image_guides(review.guides,review.name)
    group=ttk.LabelFrame(form,text='第三轮采样与标注取值',padding=8);group.grid(row=0,column=0,columnspan=2,sticky='ew',padx=8,pady=8)
    ttk.Label(group,text='第三轮最低保留比例（首次扫描长度的1%～100%；默认20%）',wraplength=500).pack(anchor='w')
    fraction=tk.StringVar(value=str(current['measurement_parameters']['third_round_fraction']*100))
    ttk.Entry(group,textvariable=fraction,width=12).pack(anchor='w',pady=4)
    scope=tk.StringVar(value='当前图片')
    ttk.Combobox(group,textvariable=scope,values=('当前图片','当前父级工程'),state='readonly',width=18).pack(anchor='w')
    source=tk.StringVar(value='当前来源：'+current['sampling_source'])
    ttk.Label(group,textvariable=source,style='Muted.TLabel').pack(anchor='w',pady=4)
    inherit=tk.BooleanVar(value=False)
    fraction.trace_add('write',lambda *_:inherit.set(False))
    def restore():
        fraction.set(str(inherited.get('third_round_fraction',.2)*100) if scope.get()=='当前图片' else '20');inherit.set(True)
        source.set('保存后恢复继承；重新识别时应用')
    def change_scope(*_):
        fraction.set(str((inherited.get('third_round_fraction',.2) if scope.get()=='当前父级工程' else current['measurement_parameters']['third_round_fraction'])*100))
        source.set('当前来源：'+('当前父级工程' if scope.get()=='当前父级工程' and inherited else current['sampling_source']))
    scope.trace_add('write',change_scope)
    command_button(group,'恢复继承',restore).pack(anchor='w')
    supplement=tk.BooleanVar(value=review.guides.get(review.name,{}).get('geometry_supplement',False))
    ttk.Checkbutton(group,text='当前图片主动开启几何补测（默认标注图只读标注）',variable=supplement).pack(anchor='w',pady=4)
    variables={}
    labels={'window':'尖峰检测窗口（奇数点）','mad_factor':'MAD阈值倍数','spike_floor_px':'尖峰最低阈值(px)',
        'min_points':'整层最少有效点','min_coverage':'最低有效覆盖率(0~1)','variation_ratio':'平行厚度变化比例',
        'variation_floor_px':'厚度变化容差下限(px)','residual_ratio':'边界残差比例','residual_floor_px':'残差容差下限(px)',
        'corner_angle_deg':'转角两边方向差阈值(度)','corner_min_run':'转角最少连续点','inner_gap_ratio':'内部短间断比例(外边界追踪)',
        'gap_guard_px':'断口端点排除距离(px)','gap_guard_ratio':'不稳定端面扩展上限/层厚',
        'gap_search_ratio':'断口稳定铜面搜索上限/层厚','gap_resume_ratio':'恢复采样支持长度/层厚'}
    labels['direction_monotonic_fraction']='持续方向偏移的最低同向比例'
    for row,(key,value) in enumerate(values.items(),1):
        if key not in DEFAULTS:continue
        ttk.Label(form,text=labels[key],padding=6).grid(row=row,column=0,sticky='w')
        variable=tk.StringVar(value=str(value));variables[key]=variable
        ttk.Entry(form,textvariable=variable,width=14).grid(row=row,column=1,padx=8,pady=4)
    actions=ttk.Frame(win,padding=8);actions.pack(fill='x')
    def reset():
        for key,v in variables.items():v.set(str(DEFAULTS[key]))
        fraction.set('20');inherit.set(False)
    def save():
        try:
            result=parameters({key:v.get() for key,v in variables.items()})
            threshold=final_fraction(float(fraction.get())/100)
        except ValueError as exc:messagebox.showerror('参数无效',str(exc),parent=win);return
        review.guides['measurement_parameters']={**review.guides.get('measurement_parameters',{}),**result}
        photo=review.guides.setdefault(review.name,{})
        photo['geometry_supplement']=supplement.get()
        with review.app.store.transaction():
            if scope.get()=='当前父级工程':
                all_settings=review.app.store.get_state('image_sampling',{});parent=all_settings.setdefault(review.rid,{})
                if inherit.get():parent.pop('third_round_fraction',None)
                else:parent['third_round_fraction']=threshold
                review.app.store._state('image_sampling',all_settings);review.guides['parent_sampling']=dict(parent)
            elif inherit.get():photo.pop('third_round_fraction',None)
            else:photo['third_round_fraction']=threshold
            drafts=review.app.store.get_state('image_guide_drafts',{});drafts[review.table['table_id']]=review.guides
            review.app.store._state('image_guide_drafts',drafts)
        win.destroy()
        review.status.set('参数已暂存，点击重新识别本组应用；当前测量没有被替换。')
    command_button(actions,'恢复默认',reset).pack(side='left')
    command_button(actions,'应用到下次识别',save,primary=True).pack(side='right')
    win.bind('<Escape>',lambda e:win.destroy())


def draw_polyline(canvas,points,zoom,color,width=1,dash=None):
    path=[]
    for p in points+[None]:
        if p is None or any(v is None for v in p):
            if len(path)>=4:canvas.create_line(*path,fill=color,width=width,**({'dash':dash} if dash else {}))
            path=[]
        else:path.extend(float(v)*zoom for v in p)
