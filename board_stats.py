"""Bounded radio history and aggregated packet statistics for the local receiver."""
import math
import time
from decoder import TYPES

PERIODS = {'hour': (3600, 60), 'day': (86400, 300), 'week': (604800, 1800)}


class Statistics:
    def __init__(self, db):
        self.db = db
        self.cache = {}
        self.last_cleanup = 0
        self.type_cache = None
        db.execute('''CREATE TABLE IF NOT EXISTS radio_history(
            received REAL PRIMARY KEY, boot INTEGER NOT NULL,
            tx_air_secs INTEGER NOT NULL, rx_air_secs INTEGER NOT NULL,
            noise_floor REAL, window_seconds REAL, tx_percent REAL, rx_percent REAL)''')
        db.commit()

        db.executescript('''
            CREATE TABLE IF NOT EXISTS packet_hourly(
                hour INTEGER NOT NULL, kind INTEGER NOT NULL, direction TEXT NOT NULL,
                count INTEGER NOT NULL, PRIMARY KEY(hour,kind,direction));
            CREATE TABLE IF NOT EXISTS stats_meta(key TEXT PRIMARY KEY,value REAL);
        ''')
        if not db.execute("SELECT 1 FROM stats_meta WHERE key='hourly_seeded'").fetchone():
            db.execute("INSERT INTO packet_hourly SELECT CAST(received/3600 AS INTEGER)*3600,kind,direction,COUNT(*) FROM packets GROUP BY 1,2,3")
            oldest = db.execute('SELECT MIN(received) FROM packets').fetchone()[0]
            if oldest is not None:
                db.execute("INSERT INTO stats_meta VALUES('hourly_since',?)", (oldest,))
            db.execute("INSERT INTO stats_meta VALUES('hourly_seeded',1)")
            db.commit()

    def record_packet(self, received, kind, direction):
        """Called only after a new unique packet insert; shares its transaction."""
        hour = int(received // 3600) * 3600
        self.db.execute('''INSERT INTO packet_hourly VALUES(?,?,?,1)
            ON CONFLICT(hour,kind,direction) DO UPDATE SET count=count+1''', (hour,kind,direction))
        self.db.execute("INSERT OR IGNORE INTO stats_meta VALUES('hourly_since',?)", (received,))
        self.db.execute('DELETE FROM packet_hourly WHERE hour<?', (hour-604800,))

    def type_history(self, now):
        """168 complete hours plus the running hour, independent of raw retention."""
        if self.type_cache and 0 <= now-self.type_cache['generated_at'] < 30:
            return self.type_cache
        start = int(now // 3600)*3600 - 604800
        points = [dict(time=start+i*3600) for i in range(169)]
        rows = list(self.db.execute("SELECT hour,kind,SUM(count) AS count FROM packet_hourly WHERE hour>=? AND hour<=? AND direction IN ('rx','tx') GROUP BY hour,kind", (start,now)))
        totals = {}
        for row in rows:
            if row['kind'] in TYPES:
                totals[row['kind']] = totals.get(row['kind'],0)+row['count']
        top = sorted(totals,key=lambda k:(-totals[k],k))[:4]
        for point in points:
            for kind in top:point['type_'+str(kind)] = 0
        for row in rows:
            if row['kind'] in top:
                points[int((row['hour']-start)//3600)]['type_'+str(row['kind'])] = row['count']
        since = self.db.execute("SELECT value FROM stats_meta WHERE key='hourly_since'").fetchone()
        output = dict(start=start,end=now,bucket_seconds=3600,period='week',generated_at=now,
                      history_since=since[0] if since else None,series=points,
                      types=[dict(kind=k,label=TYPES[k],total=totals[k]) for k in top])
        self.type_cache = output
        return output

    def latest(self):
        row = self.db.execute('SELECT * FROM radio_history ORDER BY received DESC LIMIT 1').fetchone()
        if row is None:
            return None
        result = dict(row)
        result['updated'] = result.pop('received')
        return result

    def record(self, sample):
        noise = sample.get('noise_floor')
        # Missing/sentinel/invalid values must not become a 0 dBm trace.
        if type(noise) not in (int, float) or not math.isfinite(noise) or not -200 <= noise < 0:
            noise = None
        self.db.execute('INSERT OR REPLACE INTO radio_history VALUES(?,?,?,?,?,?,?,?)', (
            sample['updated'], sample['boot'], sample['tx_air_secs'], sample['rx_air_secs'],
            noise, sample['window_seconds'], sample['tx_percent'], sample['rx_percent']))
        if sample['updated'] - self.last_cleanup >= 300:
            self.db.execute('DELETE FROM radio_history WHERE received < ?', (sample['updated'] - 604800,))
            self.last_cleanup = sample['updated']
        self.db.commit()

    def summary(self, period='day', now=None):
        if period not in PERIODS:
            raise ValueError('Ungültiger Zeitraum')
        now = time.time() if now is None else now
        cached = self.cache.get(period)
        if cached and 0 <= now - cached['generated_at'] < 30:
            return cached
        duration, step = PERIODS[period]
        start = now - duration
        series = [dict(time=start + i * step, rx=0, tx=0, noise=None,
                       noise_min=None, noise_max=None, rx_percent=None,
                       tx_percent=None, measured_seconds=0)
                  for i in range(math.ceil(duration / step))]
        rows = self.db.execute('''SELECT CAST((received-?)/? AS INTEGER) AS bucket,
                    direction, kind, COUNT(*) AS count FROM packets
                    WHERE received>=? AND received<=?
                    GROUP BY bucket,direction,kind''', (start, step, start, now))
        totals = {'rx': 0, 'tx': 0}
        types = {}
        for row in rows:
            direction = row['direction']
            if direction not in totals:
                continue
            count = row['count']
            index = min(len(series) - 1, row['bucket'])
            series[index][direction] += count
            totals[direction] += count
            item = types.setdefault(row['kind'], {'kind': row['kind'], 'label': TYPES.get(row['kind'],
                        'Nicht dekodierbar' if row['kind'] == -1 else 'Unbekannt'), 'rx': 0, 'tx': 0})
            item[direction] += count
        noise_values = [[] for _ in series]
        for row in self.db.execute('SELECT * FROM radio_history WHERE received>=? AND received<=? ORDER BY received', (start, now)):
            i = min(len(series) - 1, int((row['received'] - start) // step))
            if row['noise_floor'] is not None:
                noise_values[i].append(row['noise_floor'])
            window = row['window_seconds']
            if window is None or row['rx_percent'] is None or row['tx_percent'] is None:
                continue
            left = max(start, row['received'] - window)
            # Split measurement intervals across chart buckets, weighted by overlap.
            for k in range(max(0, int((left-start)//step)), i+1):
                point = series[k]
                overlap = max(0, min(row['received'], point['time']+step)-max(left, point['time']))
                if overlap:
                    weight = point['measured_seconds']
                    for field in ('rx_percent', 'tx_percent'):
                        point[field] = ((point[field] or 0)*weight + row[field]*overlap)/(weight+overlap)
                    point['measured_seconds'] += overlap
        for point, values in zip(series, noise_values):
            if values:
                point.update(noise=round(sum(values)/len(values), 1), noise_min=min(values), noise_max=max(values))
            for key in ('rx_percent', 'tx_percent', 'measured_seconds'):
                if point[key] is not None:
                    point[key] = round(point[key], 2)
        for item in types.values():
            item['total'] = item['rx'] + item['tx']
        oldest = self.db.execute('SELECT MIN(received) FROM packets').fetchone()[0]
        first_radio = self.db.execute('SELECT MIN(received) FROM radio_history').fetchone()[0]
        result = dict(period=period, generated_at=now, start=start, end=now, bucket_seconds=step,
                      counts=totals, total=sum(totals.values()), packet_history_since=oldest,
                      radio_history_since=first_radio, series=series,
                      types=sorted(types.values(), key=lambda item: (-item['total'], item['kind'])),
                      type_history=self.type_history(now))
        self.cache[period] = result
        return result
