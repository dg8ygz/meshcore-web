"""Private audit trail for manual hop choices, never exposed by the HTTP API."""
import json
import logging
import math
import re
import time
from aiohttp import web
from api_limits import address, client_ip, trusted_proxies

log = logging.getLogger('meshcore.audit')
MAX_RECORDS = 10000
CAPTCHA_WINDOW = 300
CAPTCHA_FAILURE_LIMIT = 5
BAN_SECONDS = 3600


def init_audit(db):
    db.execute('''CREATE TABLE IF NOT EXISTS hop_preference_audit(
        id INTEGER PRIMARY KEY, created REAL NOT NULL, client_ip TEXT,
        outcome TEXT NOT NULL, reason TEXT NOT NULL, http_status INTEGER NOT NULL,
        packet_id INTEGER, hop_index INTEGER, context TEXT, old_node TEXT, new_node TEXT, blocked_until REAL)''')
    db.execute('CREATE TABLE IF NOT EXISTS captcha_failures(id INTEGER PRIMARY KEY, client_ip TEXT NOT NULL, created REAL NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS captcha_failures_ip_time ON captcha_failures(client_ip,created)')
    db.execute('CREATE TABLE IF NOT EXISTS captcha_ip_bans(client_ip TEXT PRIMARY KEY, created REAL NOT NULL, blocked_until REAL NOT NULL)')


def safe_event(event):
    """Only bounded, typed identifiers; never copy request bodies or cookies."""
    def integer(key, maximum):
        value = event.get(key)
        return value if type(value) is int and 0 <= value <= maximum else None
    def node(key):
        value = event.get(key)
        return value if isinstance(value, str) and re.fullmatch(r'[0-9A-F]{64}', value) else None
    context = event.get('context')
    return dict(client_ip=address(event.get('client_ip')), outcome=event['outcome'],
                reason=event['reason'], http_status=event['http_status'],
                packet_id=integer('packet_id', 9223372036854775807),
                hop_index=integer('hop_index', 255),
                context=context if isinstance(context, str) and len(context) <= 256 else None,
                old_node=node('old_node'), new_node=node('new_node'), blocked_until=event.get('blocked_until'))


def write_audit(db, event):
    """Caller owns transaction, so successful changes and their audit are atomic."""
    event = safe_event(event)
    columns = ('client_ip','outcome','reason','http_status','packet_id','hop_index','context','old_node','new_node','blocked_until')
    db.execute('INSERT INTO hop_preference_audit(created,'+','.join(columns)+') VALUES(?,?,?,?,?,?,?,?,?,?,?)',
               (time.time(), *(event[key] for key in columns)))
    # Use the PK to avoid sorting/scanning the entire retained history per request.
    cutoff = db.execute('SELECT id FROM hop_preference_audit ORDER BY id DESC LIMIT 1 OFFSET ?',
                        (MAX_RECORDS-1,)).fetchone()
    if cutoff:db.execute('DELETE FROM hop_preference_audit WHERE id < ?', (cutoff[0],))


def blocked_until(db, ip):
    row = db.execute('SELECT blocked_until FROM captcha_ip_bans WHERE client_ip=?', (ip,)).fetchone()
    return row[0] if row and row[0] > time.time() else None


def record_bad_captcha(db, ip):
    now = time.time()
    db.execute('DELETE FROM captcha_failures WHERE created<=?', (now-CAPTCHA_WINDOW,))
    db.execute('DELETE FROM captcha_ip_bans WHERE blocked_until<=?', (now,))
    db.execute('INSERT INTO captcha_failures(client_ip,created) VALUES(?,?)', (ip,now))
    count = db.execute('SELECT COUNT(*) FROM captcha_failures WHERE client_ip=?', (ip,)).fetchone()[0]
    if count < CAPTCHA_FAILURE_LIMIT:return None
    until = now + BAN_SECONDS
    db.execute('INSERT OR REPLACE INTO captcha_ip_bans VALUES(?,?,?)', (ip,now,until))
    db.execute('DELETE FROM captcha_failures WHERE client_ip=?', (ip,))
    return until


def blocked_response(until):
    retry = max(1, math.ceil(until-time.time()))
    return web.json_response({'error':'ip_temporarily_blocked',
        'message':'Zugriff wegen fünf falscher Captcha- oder Passwort-Eingaben für eine Stunde gesperrt.',
        'blocked_until':until,'retry_after':retry},status=403,
        headers={'Retry-After':str(retry),'Cache-Control':'no-store'})


@web.middleware
async def ip_block_middleware(request, handler):
    until = blocked_until(request.app['board'].db, request['client_ip'])
    if until:
        if 'hop_audit' in request:request['hop_audit'].update(reason='ip_blocked',blocked_until=until)
        return blocked_response(until)
    return await handler(request)


def hop_audit_middleware(trusted=None):
    trusted = trusted if trusted is not None else trusted_proxies()

    def rejected(request, status):
        event = dict(request['hop_audit'])
        event.update(outcome='rejected', http_status=status)
        event.setdefault('reason', {413:'payload_too_large',429:'rate_limit',500:'internal_error'}.get(status,'request_rejected'))
        until = None
        try:
            db = request.app['board'].db
            with db:
                if event['reason'] in ('captcha_wrong', 'editor_wrong'):
                    until = record_bad_captcha(db, request['client_ip'])
                    event['blocked_until'] = until
                write_audit(db, event)
        except Exception:
            # Keep sanitized evidence in the service journal if SQLite is unavailable.
            log.exception('Audit database unavailable: %s', json.dumps(safe_event(event), separators=(',',':')))
        return until

    @web.middleware
    async def middleware(request, handler):
        request['trusted_proxy_ips'] = trusted
        request['client_ip'] = client_ip(request, trusted)
        if request.method != 'POST' or not request.path.endswith('/api/hop-preferences'):
            return await handler(request)
        request['hop_audit'] = {'client_ip':request['client_ip']}
        try:
            response = await handler(request)
        except web.HTTPException as exc:
            until = rejected(request, exc.status)
            if until:return blocked_response(until)
            raise
        except Exception:
            rejected(request, 500)
            raise
        if response.status >= 400:rejected(request, response.status)
        return response
    return middleware
