"""Passive, unsigned SNR reports. Never substitute the collector's own SNR."""
from collections import OrderedDict

from decoder import decode, outside_map_radius


class ReportedQuality:
    def __init__(self, nodes, receiver):
        self.nodes = nodes
        self.receiver = receiver
        self.groups = {}
        self.seen = OrderedDict()
        self.requests = OrderedDict()
        self.resolved = {}
        self.packets = self.samples = self.duplicates = self.invalid = self.omitted = 0

    def endpoint(self, prefix):
        if prefix is None:
            return {'prefix': None, 'node': None, 'state': 'unknown_sender', 'candidates': 0}
        if prefix not in self.resolved:
            matches = [n for k, n in self.nodes.items() if k.startswith(prefix)]
            nearby = [n for n in matches if not outside_map_radius(n, self.nodes[self.receiver])]
            node = nearby[0] if len(nearby) == 1 else None
            state = ('reported_id' if len(prefix) == 64 else 'probable') if node else (
                'ambiguous' if nearby else 'out_of_range' if matches else 'unknown')
            self.resolved[prefix] = {
                'prefix': prefix, 'state': state, 'candidates': len(nearby),
                'node': {k: node.get(k) for k in ('id', 'name', 'lat', 'lon', 'position_source', 'reference_name')} if node else None}
        return self.resolved[prefix]

    def add(self, packet, direction, received):
        if packet.get('kind') not in (9, 11):
            return
        # Re-read raw bytes so archived packets benefit without a DB migration.
        try:
            p = decode(packet.get('raw', ''))
        except ValueError:
            if direction == 'rx':
                self.invalid += 1
            return
        discovery = p.get('discovery', {})
        if direction == 'tx':
            if discovery.get('type') == 'request':
                self.requests[discovery['tag']] = received
                self.requests.move_to_end(discovery['tag'])
                if len(self.requests) > 1024:
                    self.requests.popitem(last=False)
            return
        if direction != 'rx':
            return
        if discovery.get('type') == 'response':
            self.packets += 1
            requested = self.requests.get(discovery['tag'])
            # Zero-hop requests cannot be relayed. Only a recent local TX is
            # evidence for the requester; an overheard request has no sender ID.
            local = (requested is not None and 0 <= received - requested <= 60
                     and self.nodes[self.receiver].get('source') == 'local')
            self.sample('discovery', self.receiver if local else None,
                        discovery['reporter_prefix'], discovery['snr'],
                        p['packet_hash'], 0, received, local)
        elif 'trace' in p:
            self.packets += 1
            trace = p['trace']
            for i, snr in enumerate(trace['snr']):
                self.sample('trace', trace['route'][i-1] if i else None,
                            trace['route'][i], snr, p['packet_hash'], i, received)

    def sample(self, source, sender, receiver, snr, packet_hash, hop, received, local=False):
        # Successive trace copies carry earlier samples again. Suppress identical
        # observations within 5 minutes, but allow a later reuse of the trace tag.
        identity = (packet_hash, hop, snr)
        previous = self.seen.get(identity)
        self.seen[identity] = received
        self.seen.move_to_end(identity)
        if len(self.seen) > 20000:
            self.seen.popitem(last=False)
        if previous is not None and 0 <= received - previous <= 300:
            self.duplicates += 1
            return
        self.samples += 1
        key = (source, sender, receiver)
        if key not in self.groups:
            if len(self.groups) >= 2000:
                self.omitted += 1
                return
            start = dict(self.endpoint(sender))
            if local:
                start['state'] = 'local_request'
            self.groups[key] = {'source': source, 'from': start, 'to': self.endpoint(receiver),
                                'verified': False, 'snr_samples': 0, 'snr_sum': 0,
                                'snr_min': snr, 'snr_max': snr, 'last_seen': 0}
        group = self.groups[key]
        group['snr_samples'] += 1
        group['snr_sum'] += snr
        group['snr_min'] = min(group['snr_min'], snr)
        group['snr_max'] = max(group['snr_max'], snr)
        if received >= group['last_seen']:
            group.update(snr_last=snr, last_seen=received, packet_hash=packet_hash)

    def finish(self):
        rows = []
        for group in self.groups.values():
            row = dict(group)
            row['snr_avg'] = round(row.pop('snr_sum') / row['snr_samples'], 2)
            rows.append(row)
        rows.sort(key=lambda r: (-r['last_seen'], r['source'], r['to']['prefix']))
        return {'packets': self.packets, 'samples': self.samples,
                'duplicate_samples': self.duplicates, 'invalid_packets': self.invalid,
                'group_count': len(rows), 'omitted_samples': self.omitted,
                'truncated': len(rows) > 300 or self.omitted > 0, 'reports': rows[:300]}
