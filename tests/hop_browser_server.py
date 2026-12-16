"""Isolierter Browser-Testserver. Kein Funkzugriff, keine Produktionsdatenbank.

Start: python tests/hop_browser_server.py --db /tmp/test.sqlite --port 18765
Nur für Tests; niemals als Produktivdienst einsetzen.
"""
import argparse
import hashlib
import asyncio
import json
from pathlib import Path
import sqlite3
import sys
import time
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from aiohttp import web
from app import hop_captcha, hop_captcha_image, save_hop_preference
from hop_preferences import Captchas, infer_route
from test_hop_preferences import fixtures, HOME, A, B

args=argparse.ArgumentParser();args.add_argument('--db',required=True);args.add_argument('--port',type=int,default=18765);args.add_argument('--fixed-captcha',action='store_true');options=args.parse_args()
db=sqlite3.connect(options.db);db.row_factory=sqlite3.Row
nodes,base,prefs=fixtures(db);nodes[A]['name']='<img src=x onerror="window.injected=true">';nodes[B]['name']='Alternative';nodes[HOME]['source']='local'
# Regression: dieselbe Bedienung muss bei zwei Byte langen Hops funktionieren.
base['hops'][1]['hash']='E253'
for key in (A,B):nodes[key]['id']='E253'+nodes[key]['id'][4:]
db.execute('CREATE TABLE IF NOT EXISTS packets(id INTEGER PRIMARY KEY)');db.execute('INSERT OR IGNORE INTO packets VALUES(1)');db.commit()

def packet():
    return dict(id=1,label='Testpaket',received_at=time.time(),direction='rx',device_time_status='unset',rssi=-80,snr=5,seq=1,boot=1,packet_hash='test',raw='00',route='flood',
                route_info=base,display_route=infer_route(base,nodes,HOME,{'E253':[nodes[A],nodes[B]]},prefs))
def status():return dict(healthy=True,connected=True,last_heartbeat=time.time(),last_packet=time.time(),sequence_gaps=0,invalid_frames=0)
board=SimpleNamespace(db=db,preferences=prefs,display_cache={},publish=lambda *args:None,decorate=lambda row,raw:packet())
async def state(request):return web.json_response(dict(status=status(),receiver=nodes[HOME],nodes=[nodes[HOME]],coverage={},neighbors=[],counts_hour={'rx':1,'tx':0},stored=1))
async def packets(request):return web.json_response({'packets':[packet()]})
async def detail(request):return web.json_response(packet())
async def index(request):return web.FileResponse(Path(__file__).resolve().parents[1]/'static/index.html')
async def events(request):
    response=web.StreamResponse(headers={'Content-Type':'text/event-stream'});await response.prepare(request)
    try:
        while True:
            await response.write(('event: status\ndata: '+json.dumps(status())+'\n\n').encode());await asyncio.sleep(5)
    except (ConnectionError,asyncio.CancelledError):pass
    return response
app=web.Application(client_max_size=1024);app['board']=board;app['captchas']=Captchas();app['editor_digest']=hashlib.sha256(b'T'*32).digest()
if options.fixed_captcha:
    from unittest.mock import patch
    original_issue=app['captchas'].issue
    def fixed_issue(session):
        with patch('hop_preferences.secrets.randbelow',return_value=1):return original_issue(session)
    app['captchas'].issue=fixed_issue
app.router.add_get('/meshcore/',index);app.router.add_static('/meshcore/static',Path(__file__).resolve().parents[1]/'static')
app.router.add_get('/meshcore/api/state',state);app.router.add_get('/meshcore/api/packets',packets);app.router.add_get('/meshcore/api/packet/{id}',detail);app.router.add_get('/meshcore/api/events',events)
app.router.add_get('/meshcore/api/hop-captcha',hop_captcha);app.router.add_get('/meshcore/api/hop-captcha/{id}.svg',hop_captcha_image);app.router.add_post('/meshcore/api/hop-preferences',save_hop_preference)
web.run_app(app,host='127.0.0.1',port=options.port,shutdown_timeout=1,access_log=None)
