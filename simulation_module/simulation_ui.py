"""Independent simulation preparation window; all Tk access stays on the UI thread."""
import copy
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
import uuid
from simulation_model import new_task,confirm,confirmed,task_issues,operation_plan,fingerprint,inventory_issues
from simulation_io import (LAYER_FIELDS,DC_FIELDS,SI_FIELDS,read_table,write_table,external_layers,
                           design_info,write_bundle,read_bundle,load_task)
from simulation_bridge import from_report,from_image
from simulation_service import save_task,saved_tasks,run_worker
from ui_design_system import command_button,ScrollableFrame,clamp_window,flow_layout,SPACE_SM,SPACE_XS
from execution_policy import WORKBENCH_POLL_MS

FIELD_LABELS=dict(name='名称',category='材料类别',thickness='厚度',unit='源单位',material='材料模板',notes='备注',status='输入状态',
    key='模板键',conductivity_s_m='导电率 S/m',permittivity='相对介电常数',loss_tangent='损耗角正切',source='参数来源',version='版本',
    source_name='数据层',target_id='目标层ID',kind='源类型',net='正端网络',component='正端器件',pins='正端引脚',
    reference_net='参考网络',reference_component='参考器件',reference_pins='参考引脚',value='源数值',mode='端口模式',
    negative_net='差分负端网络',negative_component='差分负端器件',negative_pins='差分负端引脚',impedance_ohm='参考阻抗 Ω')

def background_result(channel,operation,args):
    try:channel.put((True,operation(*args)))
    except Exception as exc:channel.put((False,str(exc)))


def wrap_bar(bar):
    widgets=bar.winfo_children()
    bar.bind('<Configure>',lambda e:flow_layout(bar,widgets,gap=SPACE_XS))
    bar.after_idle(lambda:flow_layout(bar,widgets,gap=SPACE_XS) if bar.winfo_exists() else None)


class DraftTable(ttk.Frame):
    """Edit task-local rows by stable identity; never touches a measurement record."""
    def __init__(self,parent,fields,changed,*,row_actions=True,readonly=(),busy=lambda:False,choices=lambda:{}):
        super().__init__(parent);self.fields=fields;self.changed=changed;self.readonly=set(readonly);self.busy=busy;self.choices=choices;self.records=[]
        self.columnconfigure(0,weight=1);self.rowconfigure(0,weight=1)
        self.tree=ttk.Treeview(self,columns=fields,show='headings',selectmode='extended',height=9)
        self.tree.grid(row=0,column=0,sticky='nsew')
        for key in fields:self.tree.heading(key,text=FIELD_LABELS.get(key,key));self.tree.column(key,width=130,minwidth=60,stretch=False)
        vs=ttk.Scrollbar(self,orient='vertical',command=self.tree.yview);vs.grid(row=0,column=1,sticky='ns')
        hs=ttk.Scrollbar(self,orient='horizontal',command=self.tree.xview);hs.grid(row=1,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=vs.set,xscrollcommand=hs.set)
        self.tree.bind('<Double-1>',lambda e:self.edit())
        menu=tk.Menu(self,tearoff=False);menu.add_command(label='编辑',command=self.edit)
        def context(event):
            item=self.tree.identify_row(event.y)
            if item and item not in self.tree.selection():self.tree.selection_set(item)
            menu.tk_popup(event.x_root,event.y_root)
        self.tree.bind('<Button-3>',context)
        bar=ttk.Frame(self,padding=SPACE_XS);bar.grid(row=2,column=0,sticky='ew')
        command_button(bar,'编辑',self.edit).pack(side='left',padx=SPACE_XS)
        if row_actions:
            for label,operation in [('新增',self.add),('删除',self.delete),('上移',lambda:self.move(-1)),('下移',lambda:self.move(1))]:
                command_button(bar,label,operation).pack(side='left',padx=SPACE_XS)

    def set_rows(self,records):
        self.records=copy.deepcopy(records);self.render()

    def render(self):
        selected=self.tree.selection();self.tree.delete(*self.tree.get_children())
        for index,row in enumerate(self.records):self.tree.insert('','end',iid=str(index),values=[row.get(k,'') for k in self.fields])
        self.tree.selection_set([i for i in selected if self.tree.exists(i)])

    def notify(self):self.changed(copy.deepcopy(self.records));self.render()

    def add(self):
        if self.busy():return
        row={k:'' for k in self.fields};row['id']=uuid.uuid4().hex;row['status']='manual';self.records.append(row);self.notify()

    def delete(self):
        if self.busy():return
        selected={int(i) for i in self.tree.selection()}
        if selected and messagebox.askyesno('删除草稿行','仅删除本任务所选草稿行，不修改原测量数据。',parent=self):
            self.records=[r for i,r in enumerate(self.records) if i not in selected];self.notify()

    def move(self,direction):
        if self.busy():return
        selected={int(i) for i in self.tree.selection()}
        order=sorted(selected,reverse=direction>0)
        for index in order:
            target=index+direction
            if 0<=target<len(self.records) and target not in selected:
                self.records[index],self.records[target]=self.records[target],self.records[index]
                selected.remove(index);selected.add(target)
        self.notify();self.tree.selection_set([str(i) for i in selected])

    def edit(self):
        if self.busy() or not self.tree.selection():return
        index=int(self.tree.selection()[0]);before=copy.deepcopy(self.records[index]);win=tk.Toplevel(self);win.title('编辑任务草稿')
        panel=ScrollableFrame(win);panel.pack(fill='both',expand=True);variables={}
        choices=self.choices()
        for n,key in enumerate(self.fields):
            ttk.Label(panel.body,text=FIELD_LABELS.get(key,key)).grid(row=n,column=0,sticky='w',padx=SPACE_SM,pady=SPACE_XS)
            var=tk.StringVar(win,value=str(before.get(key,'')));variables[key]=var
            if key in choices and key not in self.readonly:
                widget=ttk.Combobox(panel.body,textvariable=var,values=choices[key],state='readonly',width=43)
            else:widget=ttk.Entry(panel.body,textvariable=var,state='readonly' if key in self.readonly else 'normal',width=45)
            widget.grid(row=n,column=1,padx=SPACE_SM,pady=SPACE_XS)
        def save():
            updated={**before,**{key:var.get() for key,var in variables.items() if key not in self.readonly}}
            if any(updated.get(k)!=before.get(k) for k in ('name','category','thickness','unit') if k in self.fields):
                updated['status']='manual';updated['manual_revision']=True;updated['acknowledged']=False
            self.records[index]=updated
            try:self.notify()
            except ValueError as exc:
                self.records[index]=before;messagebox.showerror('输入无效',str(exc),parent=win);return
            win.destroy()
        command_button(panel.body,'保存草稿',save,primary=True).grid(row=len(self.fields),column=1,padx=SPACE_SM,pady=SPACE_SM)
        clamp_window(win,640,650);win.transient(self.winfo_toplevel());win.bind('<Escape>',lambda e:win.destroy())


class SimulationTransfer(tk.Toplevel):
    def __init__(self,app):
        super().__init__(app);self.app=app;self.title('仿真数据传输 · 配置工作台');self.task=new_task();self.busy=False
        self.cancel=threading.Event();self.poll_job=None;self.closed=False;self.pending_close=False;self.queue=queue.Queue()
        self.baseline=fingerprint(self.task);self.parents={f"{r.get('sn_code','')} / {r.get('project_name','')} / {r['row_id']}":r for r in app.rows}
        self.columnconfigure(0,weight=1);self.rowconfigure(1,weight=1)
        bar=ttk.Frame(self,padding=SPACE_SM);bar.grid(row=0,column=0,sticky='ew')
        self.parent_var=tk.StringVar(self);box=ttk.Combobox(bar,textvariable=self.parent_var,values=list(self.parents),state='readonly',width=52)
        box.pack(side='left');box.bind('<<ComboboxSelected>>',self.change_parent)
        for label,action in [('保存草稿',self.save),('打开已存任务',self.open_saved),('导入配置包',self.import_bundle)]:command_button(bar,label,lambda f=action:self.guard(f)).pack(side='left',padx=SPACE_XS)
        wrap_bar(bar)
        self.tabs=ttk.Notebook(self);self.tabs.grid(row=1,column=0,sticky='nsew')
        self.pages={}
        for key,title in [('stack','1 叠层审核'),('materials','2 材料模板'),('mapping','3 设计及层映射'),('electrical','4 电气配置'),('review','5 校验与配置包')]:
            page=ttk.Frame(self.tabs,padding=SPACE_SM);page.columnconfigure(0,weight=1);page.rowconfigure(1,weight=1);self.tabs.add(page,text=title);self.pages[key]=page
        self.build_stack();self.build_materials();self.build_mapping();self.build_electrical();self.build_review()
        foot=ttk.Frame(self,padding=SPACE_SM);foot.grid(row=2,column=0,sticky='ew')
        self.status=tk.StringVar(self,value='独立任务草稿；原测量表不会被修改。')
        ttk.Label(foot,textvariable=self.status,wraplength=1000).pack(side='left',fill='x',expand=True)
        self.progress=ttk.Progressbar(foot,mode='indeterminate',length=120);self.progress.pack(side='left')
        command_button(foot,'请求停止',self.cancel.set).pack(side='left',padx=SPACE_XS)
        self.protocol('WM_DELETE_WINDOW',self.close);self.bind('<Escape>',lambda e:self.close())
        self.bind('<Destroy>',self.on_destroy,add='+')
        clamp_window(self,1250,820)
        if self.parents:self.parent_var.set(next(iter(self.parents)));self.change_parent()
        self.baseline=fingerprint(self.task)

    def guard(self,action):
        if self.busy:return
        try:return action()
        except Exception as exc:messagebox.showerror('仿真配置未完成',str(exc),parent=self)

    def change_parent(self,event=None):
        if self.busy:return
        parent=self.parents.get(self.parent_var.get())
        if parent:
            if event and self.task['layers'] and parent['row_id']!=self.task['parent_id']:
                if not messagebox.askyesno('更换归属工程','当前叠层草稿保留原始来源，仅更换任务归属工程。是否继续？',parent=self):
                    self.parent_var.set(next(k for k,v in self.parents.items() if v['row_id']==self.task['parent_id']));return
            self.task['parent_id']=parent['row_id'];groups=parent.get('image_stack_tables',[])
            self.groups={f"{t.get('title','')} / {t['table_id']}":t for t in groups}
            self.group_box.configure(values=list(self.groups))
            self.group_var.set(next(iter(self.groups),''))

    def build_stack(self):
        page=self.pages['stack'];bar=ttk.Frame(page);bar.grid(row=0,column=0,sticky='ew')
        self.group_var=tk.StringVar(self);self.group_box=ttk.Combobox(bar,textvariable=self.group_var,state='readonly',width=24);self.group_box.pack(side='left')
        for label,action in [('取报告叠层',lambda:self.import_source('report')),('取指定图片组',lambda:self.import_source('image')),
                             ('导入Excel/CSV',self.import_layers),('模板',lambda:self.template(LAYER_FIELDS)),('确认叠层',self.confirm_stack)]:
            command_button(bar,label,lambda f=action:self.guard(f)).pack(side='left',padx=SPACE_XS)
        wrap_bar(bar)
        self.layers=DraftTable(page,(*LAYER_FIELDS,'status'),self.layer_changed,readonly=('status',),busy=lambda:self.busy,
            choices=lambda:dict(material=list(self.task['materials']),category=['metal','dielectric','solder_mask'],unit=['um','mm','cm','mil','inch','nm','m']))
        self.layers.grid(row=1,column=0,sticky='nsew')

    def layer_changed(self,rows):self.task['layers']=rows

    def replace_layers(self,rows):
        if self.task['layers'] and not messagebox.askyesno('替换叠层草稿','替换当前任务叠层和层映射？原测量数据不变。',parent=self):return
        self.task['layers']=rows;self.task['mapping']={};self.layers.set_rows(rows);self.mapping_rows()

    def import_source(self,kind):
        parent=self.parents.get(self.parent_var.get())
        if not parent:raise ValueError('请选择PCB父组')
        if kind=='report':rows=from_report(parent)
        else:
            table=self.groups.get(self.group_var.get())
            if not table:raise ValueError('请选择明确的图片组')
            rows=from_image(parent,table)
        self.replace_layers(rows)

    def import_layers(self):
        path=filedialog.askopenfilename(parent=self,filetypes=[('叠层模板','*.xlsx *.csv')])
        if path:self.submit(external_layers,(path,),self.replace_layers)

    def template(self,fields):
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.xlsx',filetypes=[('Excel','*.xlsx'),('CSV','*.csv')])
        if path:write_table(path,fields)

    def confirm_stack(self):
        unusual=[r for r in self.task['layers'] if r.get('status') not in ('valid','manual') and not r.get('acknowledged')]
        if unusual:
            if not messagebox.askyesno('候选／替代数据复核','以下数据不是已接受实测：\n'+'\n'.join(r['name']+': '+r.get('status','') for r in unusual)+'\n是否明确接受这些输入用于本任务？缺失厚度仍必须补齐。',parent=self):return
        trial=copy.deepcopy(self.task)
        for row in trial['layers']:
            if row in unusual:row['acknowledged']=True
        confirm(trial,'stack');self.task=trial;self.status.set('叠层已确认。修改厚度、材料或设计后需重新确认。');self.tabs.select(self.pages['mapping'])

    def build_materials(self):
        page=self.pages['materials']
        ttk.Label(page,text='逐层自选材料。conductivity_s_m单位S/m；permittivity和loss_tangent为无量纲；不内置猜测FR-4参数。',wraplength=1000).grid(row=0,column=0,sticky='w')
        fields=('key','category','conductivity_s_m','permittivity','loss_tangent','source','version')
        self.materials=DraftTable(page,fields,self.material_changed,busy=lambda:self.busy);self.materials.grid(row=1,column=0,sticky='nsew')

    def material_changed(self,rows):
        keys=[r['key'] for r in rows if r.get('key')]
        if len(set(keys))!=len(keys):
            raise ValueError('材料模板key重复，尚未写入任务。')
        self.task['materials']={r['key']:{**r} for r in rows if r.get('key')}

    def build_mapping(self):
        page=self.pages['mapping'];panel=ScrollableFrame(page,height=200);panel.grid(row=0,column=0,sticky='ew')
        self.design_text=tk.StringVar(self,value='未选择ODB++');ttk.Label(panel.body,textvariable=self.design_text,wraplength=1000).grid(row=0,column=0,columnspan=4,sticky='w')
        for c,(label,action) in enumerate([('选择ODB++压缩包',self.choose_design),('选择ODB++目录',lambda:self.choose_design(True)),('导入设计清单JSON',self.import_inventory),('按目标顺序映射',self.map_order)]):
            command_button(panel.body,label,lambda f=action:self.guard(f)).grid(row=1,column=c,padx=SPACE_XS,pady=SPACE_XS)
        self.python=tk.StringVar(self,value='D:/AI_Application/venvs/pyaedt-icepak/Scripts/python.exe')
        self.version=tk.StringVar(self,value='2025.2');self.backend=tk.StringVar(self,value='ansys')
        ttk.Entry(panel.body,textvariable=self.python,width=65).grid(row=2,column=0,columnspan=2,sticky='ew')
        ttk.Entry(panel.body,textvariable=self.version,width=12).grid(row=2,column=2)
        ttk.Combobox(panel.body,textvariable=self.backend,values=['ansys','clarity'],state='readonly',width=12).grid(row=2,column=3)
        command_button(panel.body,'检查环境',lambda:self.guard(lambda:self.native('probe'))).grid(row=3,column=0,pady=SPACE_XS)
        command_button(panel.body,'读取设计清单（试点）',lambda:self.guard(lambda:self.native('inventory'))).grid(row=3,column=1,pady=SPACE_XS)
        command_button(panel.body,'翻转目标顺序',lambda:self.guard(lambda:self.map_order(True))).grid(row=3,column=2,pady=SPACE_XS)
        self.mapping=DraftTable(page,('source_name','target_id'),self.mapping_changed,row_actions=False,readonly=('source_name',),busy=lambda:self.busy,
            choices=lambda:dict(target_id=[r['id'] for r in self.task['inventory'].get('layers',[])]))
        self.mapping.grid(row=1,column=0,sticky='nsew')

    def choose_design(self,directory=False):
        path=filedialog.askdirectory(parent=self) if directory else filedialog.askopenfilename(parent=self,filetypes=[('ODB++压缩包','*.tgz *.tar.gz *.zip')])
        if path:self.submit(design_info,(path,),self.design_loaded)

    def design_loaded(self,info):
        self.task['design']=info;self.task['inventory']={};self.task['mapping']={};self.design_text.set(info['path']);self.mapping_rows()

    def import_inventory(self):
        path=filedialog.askopenfilename(parent=self,filetypes=[('设计清单','*.json')])
        if path:
            inventory=json.loads(Path(path).read_text(encoding='utf8'));inventory['origin']='external_unverified'
            self.inventory_loaded(inventory)

    def inventory_loaded(self,inventory):
        problems=inventory_issues(inventory)
        if problems:raise ValueError('\n'.join(problems))
        self.task['inventory']=inventory;self.status.set('已读取清单；来源：'+inventory.get('origin','unknown')+'。原生设置尚未写入。');self.mapping_rows()

    def mapping_rows(self):
        self.mapping.set_rows([dict(id=r['id'],source_name=r['name'],target_id=self.task['mapping'].get(r['id'],'')) for r in self.task['layers']])

    def mapping_changed(self,rows):self.task['mapping']={r['id']:r['target_id'] for r in rows}

    def map_order(self,reverse=False):
        targets=sorted(self.task['inventory'].get('layers',[]),key=lambda r:r['order'],reverse=reverse)
        if len(targets)!=len(self.task['layers']):raise ValueError('层数不一致，不能自动按顺序映射；请逐层核对')
        self.task['mapping']={layer['id']:target['id'] for layer,target in zip(self.task['layers'],targets)};self.mapping_rows()

    def native(self,action):
        request=dict(action=action,backend=self.backend.get(),version=self.version.get(),design=copy.deepcopy(self.task['design']))
        if action=='inventory' and not self.task['design']:raise ValueError('请先选择ODB++')
        def complete(receipt):
            value=receipt['result']
            if action=='inventory':self.inventory_loaded(value)
            else:
                versions='\n'.join(k+': '+str(v or '未安装') for k,v in value.get('versions',{}).items())
                text=value['status']+'\n'+versions+'\n环境：'+('可尝试清单读取' if value['available'] else '尚未就绪')
                if not value['available']:text+='\n离线电脑请准备匹配Python/Windows架构的完整wheel目录，使用pip --no-index --find-links安装；主软件窗口及配置包功能不依赖ANSYS。'
                messagebox.showinfo('适配器能力',text,parent=self)
        self.submit(run_worker,(self.python.get(),request,self.cancel,120),complete)

    def build_electrical(self):
        page=self.pages['electrical'];bar=ttk.Frame(page);bar.grid(row=0,column=0,sticky='ew')
        self.kind=tk.StringVar(self,value='dcir');box=ttk.Combobox(bar,textvariable=self.kind,values=['dcir','si'],state='readonly',width=8);box.pack(side='left');box.bind('<<ComboboxSelected>>',lambda e:self.electrical_kind())
        for label,action in [('导入电气模板',self.import_electrical),('导出标准模板',lambda:self.template(DC_FIELDS if self.kind.get()=='dcir' else SI_FIELDS))]:command_button(bar,label,lambda f=action:self.guard(f)).pack(side='left',padx=SPACE_XS)
        wrap_bar(bar)
        self.electrical_tabs=ttk.Notebook(page);self.electrical_tabs.grid(row=1,column=0,sticky='nsew')
        self.dc=DraftTable(self.electrical_tabs,DC_FIELDS,lambda rows:self.task.update(dc_sources=rows),busy=lambda:self.busy)
        self.si=DraftTable(self.electrical_tabs,SI_FIELDS,lambda rows:self.task.update(si_ports=rows),busy=lambda:self.busy)
        self.electrical_tabs.add(self.dc,text='DCIR');self.electrical_tabs.add(self.si,text='SI端口')
        self.electrical_tabs.bind('<<NotebookTabChanged>>',self.electrical_tab_changed)
        settings=ttk.Frame(page);settings.grid(row=2,column=0,sticky='ew');self.sweep={}
        for key in ('start_hz','stop_hz','points'):
            ttk.Label(settings,text=key).pack(side='left');var=tk.StringVar(self);self.sweep[key]=var;ttk.Entry(settings,textvariable=var,width=12).pack(side='left',padx=SPACE_XS)
        command_button(settings,'保存SI扫频',lambda:self.guard(self.set_sweep)).pack(side='left')
        ttk.Label(page,text='pins使用逗号分隔；必须与目标清单器件和网络一致。DCIR kind=voltage/current/probe，单位V/A；SI mode=single/differential。',wraplength=1000).grid(row=3,column=0,sticky='w')

    def electrical_kind(self):
        self.task['task_type']=self.kind.get();self.electrical_tabs.select(self.dc if self.kind.get()=='dcir' else self.si)

    def electrical_tab_changed(self,event=None):
        kind='dcir' if self.electrical_tabs.select()==str(self.dc) else 'si'
        if not self.busy:self.kind.set(kind);self.task['task_type']=kind

    def set_sweep(self):
        values={key:var.get() for key,var in self.sweep.items()}
        try:values['points']=int(values['points'])
        except ValueError:pass
        for key,value in values.items():
            previous=self.task['setup'].get(key)
            if str(previous)==str(value):values[key]=previous
        self.task['setup'].update(values)

    def import_electrical(self):
        path=filedialog.askopenfilename(parent=self,filetypes=[('电气模板','*.csv *.xlsx')])
        if not path:return
        kind=self.kind.get()
        def complete(rows):
            fields=DC_FIELDS if kind=='dcir' else SI_FIELDS
            if rows and any(k not in rows[0] for k in fields):raise ValueError('缺少标准电气模板字段')
            key='dc_sources' if kind=='dcir' else 'si_ports';previous=self.task[key]
            old={r.get('name'):r for r in previous};new={r.get('name'):r for r in rows}
            differences=[name+': '+','.join(k for k in fields if old.get(name,{}).get(k)!=new.get(name,{}).get(k)) for name in dict.fromkeys([*old,*new]) if old.get(name)!=new.get(name)]
            if previous and not messagebox.askyesno('替换电气草稿','是否替换？选择否保留现有数据。\n'+'\n'.join(differences),parent=self):return
            self.task[key]=rows;(self.dc if kind=='dcir' else self.si).set_rows(rows)
        self.submit(read_table,(path,),complete)

    def build_review(self):
        page=self.pages['review'];bar=ttk.Frame(page);bar.grid(row=0,column=0,sticky='ew')
        for label,action in [('校验并预览',self.preview),('确认任务',self.confirm_task),('导出配置包',self.export_bundle)]:command_button(bar,label,lambda f=action:self.guard(f)).pack(side='left',padx=SPACE_XS)
        self.review=tk.Text(page,wrap='word',height=12);self.review.grid(row=1,column=0,sticky='nsew');scroll=ttk.Scrollbar(page,command=self.review.yview);scroll.grid(row=1,column=1,sticky='ns');self.review.configure(yscrollcommand=scroll.set)

    def preview(self):
        if self.task['task_type']=='si':self.set_sweep()
        issues=task_issues(self.task)
        text='\n'.join(issues) if issues else json.dumps(operation_plan(self.task) if confirmed(self.task,'task') else self.task,ensure_ascii=False,indent=2)
        self.review.delete('1.0','end');self.review.insert('1.0',text);self.status.set('存在阻断项' if issues else '配置有效；尚未执行ANSYS原生设置')

    def confirm_task(self):
        if self.task['task_type']=='si':self.set_sweep()
        confirm(self.task,'task');self.preview()

    def export_bundle(self):
        if self.task['task_type']=='si':self.set_sweep()
        path=filedialog.asksaveasfilename(parent=self,defaultextension='.zip',filetypes=[('配置包','*.zip')])
        if path:self.submit(write_bundle,(path,copy.deepcopy(self.task)),lambda _:self.status.set('配置包已生成；未执行原生设置或求解。'))

    def save(self):
        if self.task['parent_id'] not in {r['row_id'] for r in self.parents.values()}:raise ValueError('请选择现有归属父组')
        if any(v.get() for v in self.sweep.values()):self.set_sweep()
        save_task(self.app.store,self.task);self.baseline=fingerprint(self.task);self.status.set('草稿已保存，随现有完整／轻量数据库备份保留。')

    def open_saved(self):
        records=saved_tasks(self.app.store,self.task['parent_id'])
        if not records:raise ValueError('该父组没有已保存任务')
        win=tk.Toplevel(self);win.title('选择已有任务');var=tk.StringVar(win,value=records[0]['task_id'])
        ttk.Combobox(win,textvariable=var,values=[r['task_id'] for r in records],state='readonly',width=40).pack(padx=SPACE_SM,pady=SPACE_SM)
        def selected():self.load(next(r for r in records if r['task_id']==var.get()));win.destroy()
        command_button(win,'打开',lambda:self.guard(selected)).pack(pady=SPACE_SM)

    def import_bundle(self):
        path=filedialog.askopenfilename(parent=self,filetypes=[('配置包','*.zip')])
        if path:self.submit(read_bundle,(path,),self.load)

    def load(self,task):
        if fingerprint(self.task)!=self.baseline and not messagebox.askyesno('打开任务','放弃当前未保存草稿并打开？',parent=self):return
        self.task=load_task(task);self.baseline=fingerprint(self.task);self.layers.set_rows(self.task['layers'])
        self.materials.set_rows([dict(value,key=key) for key,value in self.task['materials'].items()]);self.mapping_rows()
        self.dc.set_rows(self.task['dc_sources']);self.si.set_rows(self.task['si_ports']);self.kind.set(self.task['task_type']);self.electrical_kind()
        self.design_text.set(self.task['design'].get('path','未选择ODB++'))
        for key,var in self.sweep.items():var.set(str(self.task['setup'].get(key,'')))
        for label,parent in self.parents.items():
            if parent['row_id']==self.task['parent_id']:self.parent_var.set(label);self.change_parent();break
        else:
            self.parent_var.set('');self.group_var.set('');self.groups={};self.group_box.configure(values=[])
            self.status.set('原归属工程不在当前列表，请选择现有父组后保存；原始来源保持不变。')

    def submit(self,operation,args,done):
        if self.busy:return
        self.busy=True;self.cancel.clear();self.progress.start();self.status.set('后台处理中，可请求停止；原测量数据不变。')
        threading.Thread(target=background_result,args=(self.queue,operation,args),daemon=True).start()
        def poll():
            self.poll_job=None
            try:ok,value=self.queue.get_nowait()
            except queue.Empty:self.poll_job=self.after(WORKBENCH_POLL_MS,poll);return
            self.busy=False;self.progress.stop()
            if ok and not self.cancel.is_set():self.guard(lambda:done(value))
            elif not ok and not self.pending_close:messagebox.showerror('后台任务失败',value,parent=self)
            if self.pending_close:self.close()
        self.poll_job=self.after(WORKBENCH_POLL_MS,poll)

    def close(self):
        if self.busy:
            self.pending_close=True;self.cancel.set();self.status.set('等待当前后台任务结束后关闭。');return
        if any(v.get() for v in self.sweep.values()):self.set_sweep()
        if fingerprint(self.task)!=self.baseline:
            answer=messagebox.askyesnocancel('未保存草稿','保存草稿后关闭？',parent=self)
            if answer is None:self.pending_close=False;return
            if answer:
                try:self.save()
                except Exception as exc:messagebox.showerror('保存失败',str(exc),parent=self);return
        self.closed=True
        if self.poll_job:self.after_cancel(self.poll_job)
        self.destroy()

    def on_destroy(self,event):
        if event.widget is self:
            self.cancel.set();self.closed=True
            if self.poll_job:
                self.after_cancel(self.poll_job);self.poll_job=None


def open_window(app):
    current=getattr(app,'simulation_window',None)
    if current is not None and current.winfo_exists():current.lift();return current
    app.simulation_window=SimulationTransfer(app)
    return app.simulation_window
