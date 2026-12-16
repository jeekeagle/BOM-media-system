import json
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path
import httpx, uvicorn
from yxl import app as module
from yxl.demo import marketing
from yxl.expert_engine import AnalysisResult, TheoryRoutingResult

fixture = json.loads(Path('tests/fixtures/expert-analysis-response.json').read_text(encoding='utf-8'))
async def route(scenario):
    return TheoryRoutingResult(theory_ids=['theory.01'], rationale='Local browser test fixture', uncertainty=[])
async def analyze(scenario, ids=None):
    return AnalysisResult.model_validate({**{k:fixture[k] for k in ('mode','analyses','synthesis')},'scenario':scenario})
module.route_theories_async = route
module.analyze_async = analyze

with tempfile.TemporaryDirectory(prefix='yxl-browser-') as directory, socket.socket() as sock:
    db = Path(directory) / 'isolated.sqlite'
    sock.bind(('127.0.0.1', 0))
    server = uvicorn.Server(uvicorn.Config(module.create_app(db, token=''), log_level='error'))
    thread = threading.Thread(target=server.run, kwargs={'sockets':[sock]}, daemon=True)
    url = f'http://127.0.0.1:{sock.getsockname()[1]}'
    thread.start()
    try:
        deadline = time.monotonic()+8
        while not server.started and thread.is_alive() and time.monotonic()<deadline:
            time.sleep(.03)
        assert server.started
        pop, ins, config = marketing()
        config['population_ref'] = httpx.post(url+'/v1/populations', json=pop).raise_for_status().json()
        config['instrument_ref'] = httpx.post(url+'/v1/instruments', json=ins).raise_for_status().json()
        result = subprocess.run(['node', 'tests/browser_workflow.cjs'], input=json.dumps({'url':url,'config':config}), text=True, timeout=40)
        result.check_returncode()
        with closing(sqlite3.connect(db)) as conn:
            assert conn.execute('SELECT status FROM runs').fetchall() == [('succeeded',)]
            assert json.loads(conn.execute('SELECT body FROM studies').fetchone()[0])['scenario'] == config['scenario']
        print('One succeeded run persisted; study uses analyzed scenario.')
    finally:
        server.should_exit = True
        thread.join(8)
