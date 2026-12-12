import json,os,struct,tempfile,time,unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
from decoder import decode,resolve_route

class ProtocolTests(unittest.TestCase):
    def advert(self):
        key=Ed25519PrivateKey.generate();pub=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        stamp=struct.pack('<I',1765550000);data=bytes([0x92])+struct.pack('<ii',52100000,8500000)+'Prüfknoten'.encode()
        payload=pub+stamp+key.sign(pub+stamp+data)+data
        return bytes([0x11,2,0xAB,0xCD])+payload
    def test_signed_advert_and_coordinates(self):
        p=decode(self.advert().hex());self.assertEqual(p['path'],['AB','CD']);self.assertEqual(p['advert']['name'],'Prüfknoten');self.assertAlmostEqual(p['advert']['lat'],52.1)
    def test_forged_advert_cannot_add_node(self):
        raw=bytearray(self.advert());raw[-1]^=1
        p=decode(raw.hex());self.assertIsNone(p['advert']);self.assertIn('advert_error',p)
    def test_multibyte_paths_and_transport(self):
        p=decode(bytes([0x14,0,1,0,2,0x42,0xAB,0xCD,0xEF,0x12,0x99]).hex())
        self.assertEqual(p['path'],['ABCD','EF12']);self.assertEqual(p['kind'],5)
    def test_truncation_and_reserved_path_width(self):
        for raw in ['','11','1100','11C001','1142AB','1101AA']:
            with self.subTest(raw=raw),self.assertRaises(ValueError):decode(raw)
    def test_fuzz_never_raises_unexpected_exception(self):
        for _ in range(1500):
            try:decode(os.urandom(os.urandom(1)[0]).hex())
            except ValueError:pass
    def test_missing_and_colliding_hops_never_bridged(self):
        ns={'AA00':{'id':'AA00','lat':52,'lon':8},'AA11':{'id':'AA11','lat':53,'lon':8},'BB00':{'id':'BB00','lat':54,'lon':8},'CC00':{'id':'CC00','lat':55,'lon':8}}
        p={'route':'flood','path':['AA','FF','BB']}
        r=resolve_route(p,ns,'CC00','rx')
        self.assertEqual(r['hops'][0]['state'],'ambiguous');self.assertEqual(len(r['segments']),1)
        self.assertEqual(resolve_route({'route':'direct','path':['BB']},ns,'CC00','rx')['segments'],[])
    def test_regional_matching_without_precomputed_index(self):
        nodes={'AA00':{'id':'AA00','lat':52,'lon':8},
               'AA11':{'id':'AA11','lat':-40,'lon':175},
               'BB00':{'id':'BB00','lat':52.1,'lon':8}}
        result=resolve_route({'route':'flood','path':['AA']},nodes,'BB00','rx')
        self.assertEqual(result['hops'][0]['state'],'probable')
        self.assertEqual(result['hops'][0]['node']['id'],'AA00')
        self.assertTrue(result['segments'][0]['probable'])

    def test_same_payload_grouped_across_paths(self):
        self.assertEqual(decode('1501AA1234')['packet_hash'],decode('1502AABB1234')['packet_hash'])

    def test_short_hop_uses_adjacent_300km_candidates(self):
        nodes={k:dict(id=k,name=k,lat=lat,lon=8) for k,lat in
               [('AA00',54),('AA11',56),('BB00',52),('CC00',52.2)]}
        nodes['AA22']=dict(id='AA22',name='No position',lat=None,lon=None)
        p={'route':'flood','path':['AA'],'origin':'BB00'}
        r=resolve_route(p,nodes,'CC00','rx')
        h=r['hops'][1]
        self.assertEqual(h['node']['id'],'AA00')
        self.assertEqual(h['method'],'nearby_300km')
        self.assertEqual(h['unlocated_candidates'],1)
        self.assertEqual(len(h['anchors']),2)
        self.assertTrue(all(s['probable'] for s in r['segments']))
        nodes['AA11']['lat']=52.3
        r=resolve_route(p,nodes,'CC00','rx');h=r['hops'][1]
        self.assertIsNone(h['node'])
        self.assertEqual(len(h['nearby_candidates']),2)
        self.assertEqual(r['segments'],[])

    def test_short_hop_backwards_chain_and_gap(self):
        nodes={k:dict(id=k,name=k,lat=lat,lon=8) for k,lat in
               [('AA00',52),('AA11',56),('BB00',52.1),('BB11',56),('CC00',52.2)]}
        p={'route':'flood','path':['AA','BB']}
        r=resolve_route(p,nodes,'CC00','rx')
        self.assertEqual([h['node']['id'] for h in r['hops']],['AA00','BB00','CC00'])
        p['path']=['AA','FF','BB']
        r=resolve_route(p,nodes,'CC00','rx')
        self.assertIsNone(r['hops'][0]['node'])
        self.assertNotIn('nearby_candidates',r['hops'][0])
        self.assertEqual(len(r['segments']),1)

    def test_short_hop_no_nearby_or_unknown_coordinates(self):
        nodes={k:dict(id=k,name=k,lat=lat,lon=8) for k,lat in
               [('AA00',56),('AA11',57),('CC00',52)]}
        r=resolve_route({'route':'flood','path':['AA']},nodes,'CC00','rx')
        self.assertEqual(r['hops'][0]['nearby_candidates'],[])
        self.assertIsNone(r['hops'][0]['node'])
        self.assertEqual(r['segments'],[])

    def test_short_hop_alternatives_do_not_become_anchors(self):
        nodes={k:dict(id=k,name=k,lat=lat,lon=8) for k,lat in
               [('AA00',52),('AA11',52.1),('AA22',56),
                ('BB00',52.2),('BB11',52.3),('BB22',56),('CC00',52.4)]}
        r=resolve_route({'route':'flood','path':['AA','BB']},nodes,'CC00','rx')
        self.assertNotIn('nearby_candidates',r['hops'][0])
        self.assertEqual(len(r['hops'][1]['nearby_candidates']),2)
        self.assertTrue(all(h['node'] is None for h in r['hops'][:2]))
        self.assertEqual(r['segments'],[])

class LocalTxHopTests(unittest.TestCase):
    def setUp(self):
        self.own='DB61DC'+'00'*29
        self.other='DB61DC'+'11'*29
        self.nodes={key:dict(id=key,name=key,lat=52,lon=8)
                    for key in (self.own,self.other,'DB61DC'+'22'*29)}
        self.nodes[self.own].update(name='Local receiver',source='local')

    def test_local_tx_suffix_overrides_catalog_collision_for_all_widths(self):
        for width in (2,4,6):
            prefix=self.own[:width]
            for index in (None,{prefix:list(self.nodes.values())}):
                with self.subTest(width=width,indexed=index is not None):
                    r=resolve_route({'route':'flood','path':[prefix]},self.nodes,self.own,'tx',index)
                    self.assertEqual(len(r['hops']),1)
                    h=r['hops'][0]
                    self.assertEqual(h['node']['id'],self.own)
                    self.assertEqual(h['state'],'transmitter')
                    self.assertEqual(h['method'],'local_tx_suffix')
                    self.assertNotIn('nearby_candidates',h)

    def test_same_prefix_in_rx_or_before_gap_is_not_local_identity(self):
        for direction,path in [('rx',['DB']),('tx',['DB','FF','DB'])]:
            with self.subTest(direction=direction):
                r=resolve_route({'route':'flood','path':path},self.nodes,self.own,direction)
                self.assertNotEqual(r['hops'][0]['state'],'transmitter')
                self.assertNotEqual((r['hops'][0]['node'] or {}).get('id'),self.own)
                self.assertEqual(r['segments'],[])

    def test_missing_local_identity_or_mismatched_suffix_not_forced(self):
        for source in ('radio','reference',None):
            self.nodes[self.own]['source']=source
            r=resolve_route({'route':'flood','path':['DB']},self.nodes,self.own,'tx')
            self.assertEqual(r['hops'][0]['state'],'ambiguous')
            self.assertIsNone(r['hops'][0]['node'])
        self.nodes[self.own]['source']='local'
        for path in ([],['FF'],['']):
            r=resolve_route({'route':'flood','path':path},self.nodes,self.own,'tx')
            self.assertFalse(any(h['state']=='transmitter' for h in r['hops']))
        r=resolve_route({'route':'flood','path':['DB']},self.nodes,'missing','tx')
        self.assertIsNone(r['hops'][0]['node'])
        r=resolve_route({'route':'direct','path':['DB']},self.nodes,self.own,'tx')
        self.assertEqual(r['hops'],[])

    def test_tx_anchor_never_bridges_an_unresolved_hop(self):
        self.nodes['AA00']=dict(id='AA00',name='Origin',lat=52.1,lon=8)
        r=resolve_route({'route':'flood','origin':'AA00','path':['FF','DB']},self.nodes,self.own,'tx')
        self.assertEqual(r['hops'][-1]['state'],'transmitter')
        self.assertEqual(r['segments'],[])

    def test_known_adjacent_hop_connects_to_local_sender(self):
        self.nodes['AA00']=dict(id='AA00',name='Previous hop',lat=52.1,lon=8)
        r=resolve_route({'route':'flood','path':['AA','DB']},self.nodes,self.own,'tx')
        self.assertEqual(len(r['segments']),1)
        self.assertEqual(r['segments'][0]['from_id'],'AA00')
        self.assertEqual(r['segments'][0]['to_id'],self.own)
        self.assertTrue(r['segments'][0]['probable'])

class CollectorTests(unittest.TestCase):
    def setUp(self):
        import app
        self.tmp=tempfile.TemporaryDirectory();app.DB_PATH=Path(self.tmp.name)/'test.sqlite';self.module=app;self.b=app.Board()
    def tearDown(self):self.b.db.close();self.tmp.cleanup()
    def heartbeat(self,node=None):
        self.b.receive({'v':1,'type':'heartbeat','boot':1,'seq':0,'node':node or self.module.NODE_ID,'uptime_ms':10,'queued':0,'dropped':0})
    def packet(self,seq=1):return {'v':1,'type':'packet','boot':1,'seq':seq,'ts':0,'uptime_ms':100,'dir':'rx','rssi':-110,'snr':-2.5,'raw':'15001234'}
    def test_identity_validation_and_duplicates(self):
        with self.assertRaises(ValueError):self.heartbeat('WRONG')
        with self.assertRaises(ValueError):self.b.receive(self.packet())
        self.heartbeat();self.b.receive(self.packet());self.b.receive(self.packet());self.b.receive(self.packet(4))
        self.assertEqual(self.b.duplicates,1);self.assertEqual(self.b.gaps,2);self.assertEqual(self.b.db.execute('SELECT COUNT(*) FROM packets').fetchone()[0],2)
    def test_restart_keeps_sequence_reference(self):
        self.heartbeat();self.b.receive(self.packet());self.b.db.close();self.b=self.module.Board()
        self.heartbeat();self.b.receive(self.packet(5));self.assertEqual(self.b.gaps,3)
    def test_row_limit(self):
        self.heartbeat()
        for seq in range(1,11):self.b.receive(self.packet(seq))
        original=self.module.MAX_ROWS
        try:
            self.module.MAX_ROWS=3;self.b.cleanup()
            self.assertEqual(self.b.db.execute('SELECT COUNT(*) FROM packets').fetchone()[0],3)
        finally:self.module.MAX_ROWS=original
    def test_bad_signal_and_offline_heartbeat(self):
        self.heartbeat();p=self.packet();p['rssi']=float('nan')
        with self.assertRaises(ValueError):self.b.receive(p)
        self.b.connected=True;self.assertTrue(self.b.status()['healthy']);self.b.last_heartbeat=time.time()-21;self.assertFalse(self.b.status()['healthy'])
    def test_retention_and_lazy_raw(self):
        self.heartbeat();self.b.receive(self.packet());row=self.b.db.execute('SELECT * FROM packets').fetchone();self.assertNotIn('raw',self.b.decorate(row));self.assertIn('raw',self.b.decorate(row,True))
        self.b.db.execute('UPDATE packets SET received=?',(time.time()-8*86400,));self.b.cleanup();self.assertEqual(self.b.db.execute('SELECT COUNT(*) FROM packets').fetchone()[0],0)

    def test_radio_counters_arrive_in_heartbeat_without_cli(self):
        from unittest.mock import patch
        obj={'v':1,'type':'heartbeat','boot':1,'seq':0,'node':self.module.NODE_ID,'uptime_ms':10,'queued':0,'dropped':0,'radio':{'tx_air_secs':20,'rx_air_secs':40,'noise_floor':-100}}
        with patch.object(self.module.time,'time',return_value=1000):self.b.receive(obj)
        self.assertEqual(self.b.radio.current['tx_air_secs'],20)
        obj['radio'].update(tx_air_secs=26,rx_air_secs=52)
        with patch.object(self.module.time,'time',return_value=1060):self.b.receive(obj)
        self.assertEqual(self.b.radio.current['tx_percent'],10)
        self.assertEqual(self.b.radio.current['rx_percent'],20)
        obj['radio']['tx_air_secs']=-1
        with patch.object(self.module.time,'time',return_value=1120):self.b.receive(obj)
        self.assertEqual(self.b.radio.current['updated'],1060)

    def test_device_time_fallback_in_existing_packet(self):
        packet=self.packet();packet.update(ts=1715773148,uptime_ms=2797528)
        self.heartbeat();self.b.receive(packet)
        row=self.b.db.execute('SELECT * FROM packets').fetchone()
        for raw in (False,True):
            result=self.b.decorate(row,raw)
            self.assertEqual(result['device_time_status'],'fallback')
            self.assertEqual(result['device_ts'],1715773148)
            self.assertEqual(result['received_at'],row['received'])

    def test_device_time_status_limits_and_rollover(self):
        status=self.module.device_time_status
        for packet in ({},{'device_ts':0},{'device_ts':float('nan')}):
            self.assertEqual(status(packet),'unset')
        self.assertEqual(status({'device_ts':1715773148}),'unverified')
        self.assertEqual(status({'device_ts':1797105244,'uptime_ms':2797528}),'unverified')
        # An old date alone does not establish an unsynchronized clock.
        self.assertEqual(status({'device_ts':1715773148,'uptime_ms':1000}),'unverified')
        self.assertEqual(status({'device_ts':1715770351+4294968,'uptime_ms':704}),'fallback')
        self.assertEqual(status({'device_ts':1715770355,'uptime_ms':0}),'fallback')
        self.assertEqual(status({'device_ts':1715770361,'uptime_ms':0}),'unverified')

if __name__=='__main__':unittest.main()
