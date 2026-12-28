"""Official SIwave in-process script, with a bounded private file handshake."""
import json
from simulation_postprocess import NATIVE_REPORT_WAIT


def render(request_path):
    import re
    methods=sorted(set(re.findall(r'\bdoc\.(\w+)\(',SCRIPT)))
    guard="\n    missing=[name for name in "+repr(methods)+" if not callable(getattr(doc,name,None))]\n    if missing: raise RuntimeError('Target SIwave lacks required APIs: '+', '.join(missing))\n"
    checked=SCRIPT.replace('try:\n    if request','try:'+guard+'    if request',1)
    return '# -*- coding: utf-8 -*-\nREQUEST = u' + json.dumps(str(request_path)) + '\n'+NATIVE_REPORT_WAIT+'\n'+checked


# SIwave supplies oApp/oDoc to its IronPython interpreter. Keep this Python 2 compatible.
SCRIPT = r'''
import io, json, os, time, traceback
from System.IO import File

with io.open(REQUEST, encoding='utf-8') as stream: request = json.load(stream)
root = os.path.dirname(REQUEST)
state_path = os.path.join(root, 'native-state.json')
stop_path = os.path.join(root, 'native-stop.requested')
doc = oApp.GetActiveProject()

def emit(stage, **values):
    values.update(stage=stage, timestamp=time.time())
    with io.open(os.path.join(root, 'native-events.jsonl'), 'a', encoding='utf-8') as journal: journal.write(unicode(json.dumps(values, ensure_ascii=False)) + u'\n')
    temp = state_path + '.tmp'
    with io.open(temp, 'w', encoding='utf-8') as stream: stream.write(unicode(json.dumps(values, ensure_ascii=False)))
    if File.Exists(state_path): File.Replace(temp, state_path, None)
    else: File.Move(temp, state_path)

def boundary():
    if os.path.exists(stop_path): raise RuntimeError('Cancelled at native safe boundary')

def wait_file(name):
    path = os.path.join(root, name)
    deadline = time.time() + 300
    while not os.path.isfile(path):
        boundary()
        if time.time() > deadline: raise RuntimeError('Controller handshake timeout: ' + name)
        time.sleep(.1)
    boundary()
    with io.open(path, encoding='utf-8') as stream: return json.load(stream)

try:
    if request.get('display') == 'foreground': oApp.RestoreWindow()
    if os.path.normcase(unicode(doc.GetFilePath())) != os.path.normcase(request['project']): raise RuntimeError('Wrong native project: ' + repr(unicode(doc.GetFilePath())) + ' expected ' + repr(request['project']))
    if doc.ScrGetLayoutLengthUnit().lower() != 'mm': raise RuntimeError('Native length unit must be mm')
    boundary()
    emit('inventory')
    if not doc.ScrExportComponentFile(os.path.join(root, 'native-components.cmp')): raise RuntimeError('Component export failed')
    doc.ScrExportSettingsFileSetOptions([0, 0, 0, 0, 0, 0, 1])
    if not doc.ScrExportSettingsFile(os.path.join(root, 'padstacks.sef')): raise RuntimeError('Padstack export failed')
    membership = {}
    for net in request['nets']:
        pins, parts, refs = [], [], []
        result = doc.ScrGetPinsOnNet(net, '', '', pins, parts, refs)
        if isinstance(result, tuple): code, pins, parts, refs = result
        else: code = result
        if code != 1: raise RuntimeError('Native terminal query failed: ' + net)
        membership[net] = [dict(pin=unicode(pin), part=unicode(part), ref=unicode(ref)) for pin, part, ref in zip(pins, parts, refs)]
    emit('inventory_ready', membership=membership, version=unicode(oApp.GetVersion()))
    plan = wait_file('native-plan.json')
    emit('apply')
    created=set()
    for material in request.get('materials', []):
        if material['name'] not in created and not material.get('reuse'):
            if doc.ScrAddMaterial(material['kind'],material['name'],material['values'][0],material['values'][1]) != 0: raise RuntimeError('Material creation failed: '+material['name'])
            created.add(material['name'])
        if not doc.ScrSetLayerMaterial(material['layer'],material['name']): raise RuntimeError('Layer material assignment failed: '+material['layer'])
    for part in plan.get('capacitor_parts', []):
        if not doc.ScrSetRLCValues(part, '0ohm', '0H', '100nF'): raise RuntimeError('Capacitor model update failed: ' + part)
    for layer in request['layers']:
        if not doc.ScrSetLayerThickness(layer['name'], layer['um'] / 1000., False): raise RuntimeError('Layer write failed: ' + layer['name'])
        if abs(doc.ScrGetLayerThickness(layer['name']) * 1000 - layer['um']) > max(1e-6, layer['um'] * 1e-9): raise RuntimeError('Layer readback mismatch')
    for name in plan.get('via_padstacks', []):
        if not doc.ScrSetPadstackViaPlatingAbsolute(name, unicode(plan['via_plating_um'])+'um'): raise RuntimeError('Via plating update failed: ' + name)
    for name in plan.get('surface_padstacks', []):
        if not doc.ScrSetPadstackViaPlatingRatio(name, 1.): raise RuntimeError('Solid surface pad update failed: ' + name)
    if not doc.ScrSetPowerGroundNets(request['nets'], False): raise RuntimeError('Power/ground classification failed')
    for net in doc.ScrGetNetNameList():
        if not doc.ScrSelectNet(net, 1 if unicode(net) in request['nets'] else 0): raise RuntimeError('Analysis network selection failed: ' + unicode(net))
    for name in request['owned_sources']: doc.ScrDeleteCktElem(name)
    for row in plan['placements']:
        for group in row['groups']:
            if not doc.ScrCreatePinGroups(group['part'], group['ref'], group['pins'], group['name'], False): raise RuntimeError('Pin group failed')
        if not doc.ScrPlaceCircuitElement(*row['args']): raise RuntimeError('Source write failed: ' + row['args'][0])
    if not doc.ScrSetIdealGroundNodeInDcSimulation(plan['ground_name'], 1): raise RuntimeError('Ideal ground failed')
    setup = request['setup']
    doc.ScrSetSimulationName('dc', setup['name'])
    doc.ScrSetRefineDcSimulation(1)
    doc.ScrSetMinRefinePassesInDcSimulation(int(setup['min_passes']))
    doc.ScrSetMaxRefinePassesInDcSimulation(int(setup['max_passes']))
    doc.ScrSetEnergyErrorPercentInDcSimulation(float(setup['energy_error']))
    doc.Save()
    emit('configuration_saved',layer_materials={r['name']:unicode(doc.ScrGetLayerMaterial(r['name'])) for r in request['layers']})
    wait_file('native-continue.json')
    emit('solve')
    start = time.time()
    code = int(doc.ScrRunDcSimulation(1))
    elapsed = time.time() - start
    boundary()
    if code != 0:
        errors = os.path.join(root, 'failure-messages')
        if not os.path.isdir(errors): os.mkdir(errors)
        doc.ScrSaveSimulationMessages(setup['name'], errors)
        raise RuntimeError('Native solver returned ' + unicode(code))
    emit('export', solver_code=code, solve_elapsed_s=elapsed)
    for tab, name in [('Voltage Sources','voltage_sources.csv'),('Current Sources','current_sources.csv'),('Vias','vias.csv')]:
        if doc.ScrExportElementData(setup['name'], os.path.join(root,name), tab) != 0: raise RuntimeError('Result export failed: ' + tab)
    report_path=os.path.join(root,'DCIR_report.htm')
    if doc.ScrExportDcSimReport(setup['name'], 'white', report_path) != 0: raise RuntimeError('Report export failed')
    wait_report(report_path)
    messages = os.path.join(root,'messages')
    if not os.path.isdir(messages): os.mkdir(messages)
    doc.ScrSaveSimulationMessages(setup['name'],messages)
    doc.Save()
    doc.ScrCloseProject()
    boundary()
    emit('reopen', solver_code=code, solve_elapsed_s=elapsed)
    oApp.OpenProject(request['project'])
    doc = oApp.GetActiveProject()
    if os.path.normcase(unicode(doc.GetFilePath())) != os.path.normcase(request['project']): raise RuntimeError('Reopened wrong project')
    thickness = {r['name']:float(doc.ScrGetLayerThickness(r['name']))*1000 for r in request['layers']}
    layer_materials = {r['name']:unicode(doc.ScrGetLayerMaterial(r['name'])) for r in request['layers']}
    if not doc.ScrExportSettingsFile(os.path.join(root,'padstacks.reopened.sef')): raise RuntimeError('Reopened padstack export failed')
    loop_names, loop_values = [], []
    loops = doc.ScrReadDCLoopResInfo(setup['name'], loop_names, loop_values)
    if not isinstance(loops, tuple): loops = (loops, loop_names, loop_values)
    if doc.ScrExportElementData(setup['name'], os.path.join(root,'voltage_sources.reopened.csv'), 'Voltage Sources') != 0: raise RuntimeError('Reopened results missing')
    doc.ScrCloseProject()
    emit('completed', solver_code=code, solve_elapsed_s=elapsed, thickness=thickness, layer_materials=layer_materials, loop_code=int(loops[0]), loop_names=[unicode(v) for v in loops[1]], loop_values=[unicode(v) for v in loops[2]])
except Exception:
    emit('failed', error=traceback.format_exc())
'''
