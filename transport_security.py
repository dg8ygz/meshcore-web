"""Transport metadata is trusted only across the configured proxy chain."""
from api_limits import address, trusted_proxies

LOOPBACK = {'127.0.0.1', '::1'}


def secure_transport(request):
    if request.secure:
        return True
    if request.headers.get('X-Forwarded-Proto') != 'https':
        return False
    trusted = request.get('trusted_proxy_ips')
    if trusted is None:
        trusted = trusted_proxies()
    peer = address(request.remote)
    if peer not in trusted:
        return False
    if peer not in LOOPBACK:
        return True
    # The local Apache adds its actual upstream peer as the rightmost XFF hop.
    # A direct HAMNET reader is not an HTTPS terminator. Only explicitly trusted
    # non-loopback proxies may attest the transport of a forwarded request.
    chain = request.headers.get('X-Forwarded-For', '')
    for value in reversed(chain.rsplit(',', 32)):
        hop = address(value)
        if hop is None or hop not in trusted:
            return False
        if hop not in LOOPBACK:
            return True
    return False


def local_editor_transport(request):
    return address(request.remote) in LOOPBACK and 'X-Forwarded-For' not in request.headers
