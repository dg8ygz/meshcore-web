"""Bounded replay buffer shared by SSE and ordinary HTTP polling."""
import json
import re
import secrets
from collections import deque


class LiveUpdates:
    def __init__(self, max_events=256, max_bytes=1024 * 1024):
        self.epoch = secrets.token_hex(8)
        self.sequence = 0
        self.entries = deque()
        self.bytes = 0
        self.max_events = max_events
        self.max_bytes = max_bytes

    @property
    def cursor(self):
        return f'{self.epoch}:{self.sequence}'

    def publish(self, kind, data):
        # Heartbeats are returned fresh on every poll; node changes need only
        # invalidate the client's existing state, not copy the full catalogue.
        if kind == 'status':
            return self.cursor
        payload = json.dumps({} if kind == 'nodes' else data, separators=(',', ':'))
        size = len(payload.encode())
        self.sequence += 1
        self.entries.append((self.sequence, kind, payload, size))
        self.bytes += size
        while self.entries and (len(self.entries) > self.max_events or self.bytes > self.max_bytes):
            self.bytes -= self.entries.popleft()[3]
        return self.cursor

    def read(self, cursor):
        if cursor is not None and not re.fullmatch(r'[0-9a-f]{16}:[0-9]{1,16}', cursor):
            raise ValueError('Ungültiger Live-Cursor')
        earliest = self.entries[0][0] - 1 if self.entries else self.sequence
        epoch, number = cursor.split(':') if cursor else ('', '0')
        number = int(number)
        if epoch != self.epoch or number < earliest or number > self.sequence:
            return {'cursor': self.cursor, 'resync': True, 'events': []}
        entries = [entry for entry in self.entries if entry[0] > number][:50]
        end = entries[-1][0] if entries else number
        return {'cursor': f'{self.epoch}:{end}', 'resync': False,
                'events': [{'id': f'{self.epoch}:{seq}', 'event': kind, 'data': json.loads(payload)}
                           for seq, kind, payload, _ in entries],
                'more': end < self.sequence}
