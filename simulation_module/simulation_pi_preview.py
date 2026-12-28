"""Independent DCIR interaction review; no service writes or native execution.

Renders the same reviewed workbench used by the independent simulation task
window, with no service writes in the standalone review page.
"""
from simulation_frontend import embedded_json
from simulation_frontend_logic import LOGIC
from simulation_frontend_views import STYLE
from simulation_io import load_task
from simulation_parameters import upgrade_task
from simulation_dcir_workbench import CORE, CSS, BODY, UI, PI_CORE




def render_review(task):
    task = upgrade_task(load_task(task))
    pi_core = PI_CORE
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
            'script-src \'unsafe-inline\'; style-src \'unsafe-inline\'; img-src data:; connect-src \'none\'">'
            '<title>DCIR源与探针配置 · 独立交互审核</title><style>' + STYLE + CSS + '</style></head><body>'
            + BODY + '<script type="application/json" id="task-data">' + embedded_json(task)
            + '</script><script>' + LOGIC + pi_core + CORE + UI + '</script></body></html>')
