"""An explicit editor credential is required for shared map changes."""
import hashlib
import hmac
import os
from pathlib import Path
from aiohttp import web
from api_limits import address, trusted_proxies


def load_editor_digest():
    directory = os.environ.get('CREDENTIALS_DIRECTORY')
    if not directory:
        return None  # Reading stays available; editing fails closed.
    try:
        secret = (Path(directory) / 'meshcore-editor').read_bytes().strip()
    except FileNotFoundError:
        return None
    if len(secret) < 32 or len(secret) > 128:
        raise ValueError('Bearbeiter-Zugang benötigt 32 bis 128 Bytes')
    return hashlib.sha256(secret).digest()


def require_editor(request):
    audit = request.setdefault('hop_audit', {})
    digest = request.app.get('editor_digest')
    if digest is None:
        audit['reason'] = 'editor_unconfigured'
        raise web.HTTPServiceUnavailable(text='Gemeinsame Änderungen sind derzeit gesperrt.')
    peer = address(request.remote)
    secure = request.secure or (peer in trusted_proxies() and request.headers.get('X-Forwarded-Proto') == 'https')
    # Allow a local SSH tunnel / isolated tests, but not HTTP through a proxy.
    local = peer in {'127.0.0.1', '::1'} and 'X-Forwarded-For' not in request.headers
    if not secure and not local:
        audit['reason'] = 'editor_https_required'
        raise web.HTTPForbidden(text='Bearbeiten ist nur über HTTPS oder einen lokalen SSH-Tunnel möglich.')
    supplied = request.headers.get('X-MeshCore-Editor-Key', '')
    if not supplied:
        audit['reason'] = 'editor_required'
        raise web.HTTPForbidden(text='Zum Speichern wird das Bearbeiter-Passwort benötigt.')
    if len(supplied) > 128 or not hmac.compare_digest(hashlib.sha256(supplied.encode()).digest(), digest):
        audit['reason'] = 'editor_wrong'
        raise web.HTTPForbidden(text='Bearbeiter-Passwort ungültig.')
