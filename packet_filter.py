"""Read-only search of observed path IDs and displayed station assignments.

No payload decryption and no new station identity inference. Short IDs can collide.
"""
import asyncio
import json
import re


def normalize_filter(value):
    value = value.strip()
    if len(value) > 80:
        raise ValueError('Der Stationsfilter darf höchstens 80 Zeichen enthalten.')
    compact = re.sub(r'[ :\-]', '', value)
    if re.fullmatch(r'(?:[0-9a-fA-F]{2}){1,3}', compact):
        return compact.upper(), True
    return value.lower(), False


def packet_matches(packet, query, is_hex):
    if not query:
        return True
    route = packet.get('display_route') or packet.get('route_info') or {}
    hops = route.get('hops', [])
    if is_hex:
        ids = list(packet.get('path') or [])
        ids.extend((packet.get('trace') or {}).get('route', []))
        ids.append(packet.get('origin') or '')
        ids.extend(hop.get('hash') or '' for hop in hops)
        ids.extend((hop.get('node') or {}).get('id') or '' for hop in hops)
        return any(value.upper().startswith(query) for value in ids)
    names = [(hop.get('node') or {}).get('name') or '' for hop in hops]
    names.append((packet.get('advert') or {}).get('name') or '')
    return any(query in name.lower() for name in names)


async def filtered_packets(board, clauses, args, limit, query, is_hex, receiver_id):
    """Search before LIMIT, yielding between bounded batches for the collector.

    Cheap raw-path checks avoid resolving every historical route for a rare name.
    Final matching always uses the same displayed assignments as the live browser.
    """
    node_ids = {key for key, node in board.route_nodes.items()
                if query in (node.get('name') or '').lower()} if not is_hex else set()
    prefixes = {key[:width].upper() for key in node_ids for width in (2, 4, 6)}
    receiver = board.route_nodes.get(receiver_id, {})
    home_matches = (receiver_id.upper().startswith(query) if is_hex
                    else query in (receiver.get('name') or '').lower())
    # Freeze the upper ID so incoming packets cannot prolong the history scan.
    before = board.db.execute('SELECT COALESCE(MAX(id),0)+1 FROM packets').fetchone()[0]
    matches = []
    while True:
        where = ' AND '.join([*clauses, 'id<?'])
        rows = board.db.execute(
            'SELECT * FROM packets WHERE ' + where + ' ORDER BY id DESC LIMIT 256',
            [*args, before]).fetchall()
        if not rows:
            return matches
        for row in rows:
            before = row['id']
            raw = json.loads(row['data'])
            path = list(raw.get('path') or [])
            path.extend((raw.get('trace') or {}).get('route', []))
            origin = raw.get('origin') or ''
            possible = home_matches and raw.get('route') == 'flood'
            if is_hex:
                # A short observed hash may resolve to a longer matching node ID.
                possible = possible or origin.upper().startswith(query) or any(
                    value.upper().startswith(query) or query.startswith(value.upper())
                    for value in path if value)
            else:
                possible = possible or origin in node_ids or any(
                    value.upper() in prefixes for value in path)
                possible = possible or query in ((raw.get('advert') or {}).get('name') or '').lower()
            if possible:
                decorated = board.decorate(row)
                if packet_matches(decorated, query, is_hex):
                    matches.append(decorated)
                    if len(matches) >= limit:
                        return matches
        await asyncio.sleep(0)
