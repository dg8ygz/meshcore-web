"""Wire format, direction and provenance of passive reception reports."""
import json
import struct
import unittest

from activity import Activity
from decoder import decode
from reported_quality import ReportedQuality


def trace(route, snrs, flags=0, tag=1):
    body = struct.pack('<II', tag, 0) + bytes([flags]) + bytes.fromhex(route)
    return (bytes([0x26, len(snrs)]) + struct.pack(f'{len(snrs)}b', *snrs) + body).hex()


def discovery(prefix, snr=-36, tag=1):
    return (b'\x2e\x00\x92' + struct.pack('b', snr) + struct.pack('<I', tag) + bytes.fromhex(prefix)).hex()


def request(tag=1):
    return (b'\x2e\x00\x80\x04' + struct.pack('<I', tag)).hex()


class ReportWireTests(unittest.TestCase):
    def test_trace_signed_quarters_and_not_hop_hashes(self):
        p = decode(trace('AABBCC', [-36, 0, 50]))
        self.assertEqual(p['path'], [])
        self.assertEqual(p['trace']['route'], ['AA', 'BB', 'CC'])
        self.assertEqual(p['trace']['snr'], [-9, 0, 12.5])
        self.assertFalse(p['encrypted'])

    def test_observed_real_trace_and_hash_widths(self):
        p = decode('260132FA981D6B00000000018391')
        self.assertEqual(p['trace']['route'], ['8391'])
        self.assertEqual(p['trace']['snr'], [12.5])
        for flags, width in enumerate((1, 2, 4, 8)):
            with self.subTest(width=width):
                p = decode(trace('AB'*width + 'CD'*width, [-128, 127], flags))
                self.assertEqual(p['trace']['route'], ['AB'*width, 'CD'*width])
                self.assertEqual(p['trace']['snr'], [-32, 31.75])

    def test_discovery_complete_and_prefix_only(self):
        for size in (8, 32):
            p = decode(discovery('AA'*size))
            self.assertEqual(p['discovery']['reporter_prefix'], 'AA'*size)
            self.assertEqual(p['discovery']['snr'], -9)
            self.assertEqual(p['discovery']['type'], 'response')
        self.assertEqual(decode(request())['discovery'], {'type': 'request', 'tag': 1})

    def test_malformed_reports_rejected(self):
        cases = ['2600AA', trace('AA', [1, 2]), trace('AABBCC', [1], flags=1),
                 trace('AA'*64, [1]*64), discovery('AA'*7), discovery('AA'*33), '2E00920000']
        for raw in cases:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                decode(raw)

    def test_only_direct_zero_hop_discovery_produces_reports(self):
        good = discovery('AA'*8)
        self.assertNotIn('discovery', decode('2D'+good[2:]))
        self.assertNotIn('discovery', decode('2E01CC'+good[4:]))
        self.assertNotIn('discovery', decode('2E00A001'))


class ReportAggregationTests(unittest.TestCase):
    def setUp(self):
        self.aid = 'AA'+'00'*31
        self.bid = 'BB'+'00'*31
        self.home = 'CC'+'00'*31
        self.nodes = {k: {'id': k, 'name': name, 'lat': 52+i*.1, 'lon': 8, 'source': 'local' if k == self.home else 'reference'}
                      for i, (k, name) in enumerate(((self.aid, 'A'), (self.bid, 'B'), (self.home, 'Home')))}
        self.r = ReportedQuality(self.nodes, self.home)

    def add(self, raw, ts=10, direction='rx'):
        # Old DB records have no trace/discovery objects and wrong trace paths.
        kind = (int(raw[:2], 16) >> 2) & 15
        self.r.add({'kind': kind, 'raw': raw, 'snr': 29, 'path': ['FF']}, direction, ts)

    def test_discovery_is_received_by_reporter_not_local_collector(self):
        self.add(discovery(self.aid))
        report = self.r.finish()['reports'][0]
        self.assertIsNone(report['from']['node'])
        self.assertEqual(report['from']['state'], 'unknown_sender')
        self.assertEqual(report['to']['node']['id'], self.aid)
        self.assertEqual(report['snr_last'], -9)  # NOT the collector's +29 dB
        self.assertFalse(report['verified'])

    def test_discovery_only_local_tx_identifies_requester_with_timeout(self):
        self.add(request(), 1, 'rx')
        self.add(discovery(self.aid), 2)
        self.add(request(2), 3, 'tx')
        self.add(discovery(self.aid, tag=2), 63)
        self.add(discovery(self.aid, tag=2, snr=4), 64)
        reports = self.r.finish()['reports']
        local = [r for r in reports if r['from']['state'] == 'local_request']
        unknown = [r for r in reports if r['from']['state'] == 'unknown_sender']
        self.assertEqual(len(local), 1)
        self.assertEqual(local[0]['from']['node']['id'], self.home)
        self.assertEqual(local[0]['snr_samples'], 1)
        self.assertEqual(unknown[0]['snr_samples'], 2)

    def test_trace_direction_and_unknown_origin(self):
        self.add(trace('AABBCC', [-4, 8, 12]))
        reports = self.r.finish()['reports']
        pairs = {(r['from']['prefix'], r['to']['prefix']): r['snr_last'] for r in reports}
        self.assertEqual(pairs, {(None, 'AA'): -1, ('AA', 'BB'): 2, ('BB', 'CC'): 3})
        # Final route entry is not assumed to be the original sender.
        self.assertIsNone(next(r for r in reports if r['to']['prefix'] == 'AA')['from']['node'])

    def test_accumulating_trace_duplicates_and_later_tag_reuse(self):
        self.add(trace('AABB', [-4]), 10)
        self.add(trace('AABB', [-4, 8]), 11)
        self.add(trace('AABB', [-4, 8]), 12)
        self.add(trace('AABB', [-4, 8]), 400)
        result = self.r.finish()
        self.assertEqual(result['samples'], 4)
        self.assertEqual(result['duplicate_samples'], 3)
        self.assertTrue(all(r['snr_samples'] == 2 for r in result['reports']))

    def test_tx_reports_not_counted_and_zero_sample_trace(self):
        self.add(discovery(self.aid), direction='tx')
        self.add(trace('AA', [4]), direction='tx')
        self.add(trace('AA', []))
        self.assertEqual(self.r.finish()['reports'], [])
        self.assertEqual(self.r.finish()['samples'], 0)

    def test_collision_unknown_coordinates_and_radius_are_not_hidden(self):
        collision = 'AA'+'11'*31
        self.nodes[collision] = dict(id=collision, name='Collision', lat=None, lon=None)
        self.nodes[self.bid].update(lat=-40, lon=175)
        self.add(trace('AABB', [4, 8]))
        reports = {r['to']['prefix']: r for r in self.r.finish()['reports']}
        self.assertEqual(reports['AA']['to']['state'], 'ambiguous')
        self.assertIsNone(reports['AA']['to']['node'])
        self.assertEqual(reports['BB']['to']['state'], 'out_of_range')
        self.assertIsNone(reports['BB']['to']['node'])

    def test_corrupt_archive_report_is_skipped(self):
        self.add('2600AA')
        self.assertEqual(self.r.finish()['invalid_packets'], 1)
        self.assertEqual(self.r.finish()['samples'], 0)

    def test_activity_keeps_local_statistics_separate_and_reads_archives(self):
        a = Activity(self.nodes, {}, self.home)
        for raw, direction in [(request(), 'tx'), (discovery(self.aid), 'rx'), (trace('AABB', [-4, 8]), 'rx')]:
            p = {'kind': (int(raw[:2], 16)>>2)&15, 'raw': raw, 'snr': 29, 'route': 'direct', 'path': ['FF']}
            a.add({'received': 10, 'direction': direction, 'data': json.dumps(p)})
        result = a.finish('day', 20)
        self.assertEqual(result['neighbors'], [])
        self.assertEqual(result['edges'], [])
        self.assertEqual(result['rx_packets'], 2)
        self.assertEqual(result['reported_quality']['samples'], 3)

    def test_response_is_bounded_and_reports_truncation(self):
        for i in range(310):
            self.add(discovery(f'{i:016X}'), ts=i)
        result = self.r.finish()
        self.assertEqual(len(result['reports']), 300)
        self.assertTrue(result['truncated'])
        self.assertEqual(result['group_count'], 310)
        self.assertEqual(result['samples'], 310)


if __name__ == '__main__':
    unittest.main()
