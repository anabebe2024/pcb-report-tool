"""SIwave in-process export only; never invokes a solver or saves the source."""
import json
from simulation_postprocess import NATIVE_REPORT_WAIT


def render(path):
    return '# -*- coding: utf-8 -*-\nREQUEST = u'+json.dumps(str(path))+'\n'+NATIVE_REPORT_WAIT+'\n'+SCRIPT


# This IronPython API needs plain ASCII unit option strings, not JSON Unicode values.
SCRIPT=r'''
import io,json,os,time,traceback
import xml.etree.ElementTree as ET
with io.open(REQUEST,encoding='utf8') as stream:request=json.load(stream)
request['units']={str(k):str(v) for k,v in request['units'].items()}
root=os.path.dirname(REQUEST)
events=os.path.join(root,'events');os.makedirs(events)
doc=oApp.GetActiveProject()
def boundary():
    if os.path.exists(os.path.join(root,'stop.requested')):raise RuntimeError('Cancelled at export boundary')
def emit(row,state,**values):
    values.update(id=row['id'],state=state)
    path=os.path.join(events,row['id']+'-'+state+'.json')
    with io.open(path+'.tmp','w',encoding='utf8') as stream:stream.write(unicode(json.dumps(values,ensure_ascii=False)))
    os.rename(path+'.tmp',path)
tabs={'voltage_sources':'Voltage Sources','current_sources':'Current Sources','vias':'Vias','bondwires':'Bondwires','voltage_probes':'Voltage Probes'}
cloud_cache={}
def prepare_report(folder):
    # First result activation can reset native display units; apply settings only after it completes.
    path=os.path.join(folder,'prepare.htm')
    if int(doc.ScrExportDcSimReport(request['analysis'],'white',path))!=0:raise RuntimeError('Result activation failed')
    wait_report(path)

def export_cloud(row):
    key=tuple(row['networks'])
    if key not in cloud_cache:
        related=[r for r in request['jobs'] if r['item'] in ('voltage','current_density','power_density','via_current') and tuple(r['networks'])==key]
        folder=os.path.join(root,'plots','network_'+str(len(cloud_cache)+1));os.makedirs(folder)
        xml=ET.Element('dc_plot_filters');nets=ET.SubElement(xml,'nets');layers=ET.SubElement(xml,'layers')
        missing=set(key)-set(native_nets)
        if missing:raise RuntimeError('Selected networks absent in native result: '+unicode(sorted(missing)))
        for name in native_nets:
            net=ET.SubElement(nets,'net');ET.SubElement(net,'net_name').text=name;ET.SubElement(net,'visible').text='1' if name in key else '0'
        fields={'voltage':'voltage','current_density':'current','power_density':'power','via_current':'via-current'}
        for name in request['context']['layers']+['[--All Bondwires/Vias--]']:
            layer=ET.SubElement(layers,'layer');ET.SubElement(layer,'layer_name').text=name;filters=ET.SubElement(layer,'layer_filters')
            enabled={fields[r['item']] for r in related if name in r['layers'] or r['item']=='via_current' and name=='[--All Bondwires/Vias--]'}
            for quantity in ('voltage','current','power','via-current'):ET.SubElement(filters,quantity).text='1' if quantity in enabled else '0'
        xmlpath=os.path.join(folder,'filters.xml');ET.ElementTree(xml).write(xmlpath,encoding='utf-8',xml_declaration=True)
        if int(doc.ScrExportDcSimReportOptions(False,xmlpath))!=0:raise RuntimeError('Plot filters rejected')
        prepare_report(folder)
        units=request['units']
        for r in related:
            plot_type={'voltage':'Voltage','current_density':'CurrentDensity','power_density':'PowerDensity','via_current':'ViaCurrent'}[r['item']]
            scale=r['scale'];low=float(scale['minimum']) if scale['mode']=='fixed' else -1;high=float(scale['maximum']) if scale['mode']=='fixed' else -1
            for layer in (['AllBondwires/Vias'] if r['item']=='via_current' else r['layers']):
                if int(doc.ScrExportDcSimReportScaling(layer,plot_type,low,high,scale['logarithmic']))!=0:raise RuntimeError('Plot scale rejected')
        # Scaling updates can restore native units; set requested units after all per-layer changes.
        if int(doc.ScrExportDcSimReportUnits(units['current_density'],units['voltage'],units['power_density']))!=0:raise RuntimeError('Plot units rejected')
        # Apply the same Fit All command as Ctrl+D after filters/settings, before rendering.
        doc.ScrFitAll()
        if int(doc.ScrExportDcSimReportColorBarProperties(14,3,False,False))!=0:raise RuntimeError('Plot precision rejected')
        path=os.path.join(folder,'plot.htm')
        if int(doc.ScrExportDcSimReport(request['analysis'],'white',path))!=0:raise RuntimeError('Filtered plot export failed')
        wait_report(path)
        images={}
        for base,dirs,names in os.walk(os.path.splitext(path)[0]+'_files'):
            for n in names:
                if n.lower().endswith('.png'):images[n]=os.path.join(base,n)
        cloud_cache[key]=(images,xmlpath)
    images,xmlpath=cloud_cache[key]
    prefix={'voltage':'VLT','current_density':'CUR','power_density':'PWR','via_current':'VIA'}[row['item']]
    expected=[prefix+'_'+layer+'.png' for layer in row['layers']] if row['item']!='via_current' else ['VIA_VIA.png']
    if any(n not in images for n in expected):raise RuntimeError('Requested layer/quantity image absent: '+unicode(expected))
    emit(row,'success',files=[os.path.relpath(images[n],root) for n in expected]+[os.path.relpath(xmlpath,root)])

try:
    doc.ScrFitAll()
    native_nets=[unicode(n) for n in doc.ScrGetNetNameList()]
    for row in request['jobs']:
        try:
            boundary();emit(row,'running',phase=row['label'])
            folder=os.path.join(root,'reports' if row['item']=='report' else 'tables',row['id'])
            if not os.path.isdir(folder):os.makedirs(folder)
            if row['item']=='report':
                path=os.path.join(folder,'DCIR_report.htm')
                if int(doc.ScrExportDcSimReportOptions(False,''))!=0:raise RuntimeError('Report options rejected')
                prepare_report(folder)
                if int(doc.ScrExportDcSimReportUnits(request['units']['current_density'],request['units']['voltage'],request['units']['power_density']))!=0:raise RuntimeError('Report units rejected')
                if int(doc.ScrExportDcSimReportColorBarProperties(14,3,False,False))!=0:raise RuntimeError('Report precision rejected')
                doc.ScrFitAll()
                if int(doc.ScrExportDcSimReport(request['analysis'],'white',path))!=0:raise RuntimeError('Report export failed')
                wait_report(path)
                relatives=[];directories=[]
                for name in os.listdir(folder):
                    if name in ('prepare.htm','prepare_files'):continue
                    p=os.path.join(folder,name);rel=os.path.relpath(p,root)
                    if os.path.isdir(p):directories.append(rel)
                    else:relatives.append(rel)
                emit(row,'success',files=relatives,resource_dirs=directories)
            elif row['item'] in ('voltage','current_density','power_density','via_current'):
                export_cloud(row)
            elif row['item']=='power_tree':
                folder=os.path.join(root,'power_tree');os.makedirs(folder)
                csvpath=os.path.join(folder,'thresholds.csv');path=os.path.join(folder,'PowerTree.png')
                with io.open(csvpath,'w',encoding='utf8') as stream:
                    stream.write(u'Include,Component Name,Current Threshold (A),Voltage Threshold,Voltage Percentage (%),Voltage Value (V)\n')
                    for node in row['settings']['nodes']:
                        if node['voltage_mode']!='percentage':raise RuntimeError('Only verified percentage thresholds are supported')
                        name=u'"'+unicode(node['id']).replace(u'"',u'""')+u'"'
                        stream.write(u'Yes,'+name+u','+unicode(node['current_limit'])+u',Percentage,'+unicode(node['voltage_limit'])+u',\n')
                doc.ScrActivateDcPowerTreePinAggregation(row['settings']['aggregate_pins']);doc.ScrShowDcPowerTreePowerLossOfNets(row['settings']['net_power'])
                if int(doc.ScrExportDcPowerTree(request['analysis'],csvpath,path))!=0:raise RuntimeError('Power Tree export failed')
                import clr
                clr.AddReference('System.Windows.Forms')
                from System.Windows.Forms import Application
                deadline=time.time()+120
                while time.time()<deadline:
                    boundary();Application.DoEvents()
                    if os.path.isfile(path) and os.path.getsize(path)>0:break
                    time.sleep(.2)
                if not os.path.isfile(path) or not os.path.getsize(path):raise RuntimeError('Power Tree image is empty')
                emit(row,'success',files=[os.path.relpath(path,root),os.path.relpath(csvpath,root)])
            elif row['item'] in tabs:
                path=os.path.join(folder,row['item']+'.dc')
                if int(doc.ScrExportElementData(request['analysis'],path,tabs[row['item']]))!=0:raise RuntimeError('Element export failed')
                emit(row,'success',files=[os.path.relpath(path,root)])
            elif row['item']=='loop_resistance':
                names=[];values=[]
                if int(doc.ScrReadDCLoopResInfo(request['analysis'],names,values))!=0 or len(names)!=len(values):raise RuntimeError('Loop resistance read failed')
                path=os.path.join(folder,'loop_resistance.csv')
                with io.open(path,'w',encoding='utf8') as stream:
                    stream.write(u'Source,Resistance / Ohm\n')
                    for n,v in zip(names,values):stream.write(u'"'+unicode(n).replace(u'"',u'""')+u'",'+unicode(v)+u'\n')
                emit(row,'success',files=[os.path.relpath(path,root)])
            else:emit(row,'unsupported',reason='No verified native exporter')
        except Exception as exc:emit(row,'cancelled' if os.path.exists(os.path.join(root,'stop.requested')) else 'failed',reason=unicode(exc))
finally:doc.ScrCloseProject()
'''
