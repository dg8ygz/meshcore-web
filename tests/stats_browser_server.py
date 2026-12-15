"""Synthetic, isolated dashboard preview. Never connects to a radio."""
import math
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from aiohttp import web
from app import Board, create_app

work=tempfile.TemporaryDirectory()
with patch('app.DB_PATH',Path(work.name)/'db'):
    board=Board()
now=time.time()
for i in range(1440):
    stamp=now-86400+i*60
    board.statistics.record(dict(updated=stamp,boot=1,tx_air_secs=i,rx_air_secs=i*3,
        noise_floor=-112+math.sin(i/30)*4+(9 if 850<i<870 else 0),
        window_seconds=60 if not 400<i<420 else None,
        tx_percent=3+math.sin(i/20)*2 if not 400<i<420 else None,
        rx_percent=11+math.sin(i/17)*6 if not 400<i<420 else None))
    for j in range(4+i%8):
        board.db.execute('INSERT INTO packets(received,boot,seq,direction,kind,hash,data) VALUES(?,?,?,?,?,?,?)',
                         (stamp,1,i*20+j,'tx' if j==0 else 'rx',[0,2,4,5,7,8][j%6],str(i*20+j),'{}'))
board.db.execute("DELETE FROM stats_meta WHERE key='hourly_seeded'");board.db.commit()
from board_stats import Statistics
board.statistics=Statistics(board.db)
board.db.commit();board.radio.current=board.statistics.latest();board.connected=True;board.last_heartbeat=now
board.heartbeat=dict(dropped=0,boot=1)
app=create_app();app.cleanup_ctx.clear();app['board']=board
web.run_app(app,host='127.0.0.1',port=18765,access_log=None)
