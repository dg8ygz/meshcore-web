"""Seven-day per-region counters, with incremental, restart-safe archive seeding."""
import asyncio
import json
import time
from regions import decode_region, region_label

PERIOD_SECONDS = {'hour': 3600, 'day': 86400, 'week': 604800}


class RegionStatistics:
    def __init__(self, db):
        self.db = db
        self.cache = {}
        self.ready = False
        self.last_cleanup = 0
        db.executescript('''
            CREATE TABLE IF NOT EXISTS region_events(
                packet_id INTEGER PRIMARY KEY, received REAL NOT NULL,
                direction TEXT NOT NULL, label TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS region_events_time ON region_events(received);
            CREATE TABLE IF NOT EXISTS region_meta(key TEXT PRIMARY KEY,value INTEGER);
        ''')
        db.commit()

    def record(self, packet_id, received, direction, region):
        if direction not in ('rx', 'tx'):
            return
        self.db.execute('INSERT OR IGNORE INTO region_events VALUES(?,?,?,?)',
                        (packet_id, received, direction, region_label(region)))
        # Same transaction as packet insert: duplicate live/backfill copies count once.
        if received - self.last_cleanup >= 300:
            self.db.execute('DELETE FROM region_events WHERE received<?', (received-604800,))
            self.last_cleanup = received

    def seed_batch(self, now=None, limit=250):
        now = time.time() if now is None else now
        cursor = self.db.execute("SELECT value FROM region_meta WHERE key='seed_id'").fetchone()
        after = cursor[0] if cursor else 0
        rows = list(self.db.execute('SELECT id,received,direction,data FROM packets WHERE id>? ORDER BY id LIMIT ?',
                                    (after, limit)))
        # No cursor or transaction is kept open across an await.
        with self.db:
            for row in rows:
                if now-604800 <= row['received'] <= now:
                    try:
                        value = json.loads(row['data'])
                        region = decode_region(value.get('raw'))
                    except (ValueError, AttributeError):
                        region = decode_region(None)
                    self.record(row['id'], row['received'], row['direction'], region)
            if rows:
                self.db.execute("INSERT OR REPLACE INTO region_meta VALUES('seed_id',?)", (rows[-1]['id'],))
            self.db.execute('DELETE FROM region_events WHERE received<?', (now-604800,))
        self.ready = len(rows) < limit
        self.cache.clear()
        return self.ready

    async def seed(self):
        while not self.seed_batch():
            await asyncio.sleep(.02)

    def summary(self, period, now=None):
        if period not in PERIOD_SECONDS:
            raise ValueError('Ungültiger Zeitraum')
        now = time.time() if now is None else now
        cached = self.cache.get(period)
        if cached and 0 <= now-cached['generated_at'] < 30:
            return cached
        start = now-PERIOD_SECONDS[period]
        items = {}
        for row in self.db.execute('''SELECT label,direction,COUNT(*) AS count FROM region_events
                    WHERE received>=? AND received<=? GROUP BY label,direction''', (start, now)):
            item = items.setdefault(row['label'], dict(label=row['label'], rx=0, tx=0))
            item[row['direction']] = row['count']
        for item in items.values():
            item['total'] = item['rx'] + item['tx']
        oldest = self.db.execute('SELECT MIN(received) FROM region_events').fetchone()[0]
        result = dict(items=sorted(items.values(), key=lambda item: (-item['total'], item['label'])),
                      total=sum(item['total'] for item in items.values()),
                      history_since=oldest, backfill_complete=self.ready, generated_at=now)
        self.cache[period] = result
        return result
