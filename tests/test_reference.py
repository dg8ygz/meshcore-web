import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import app
import reference
from decoder import resolve_route


def entry(prefix, name='Referenz'):
    return {'id':prefix+'0'*(64-len(prefix)), 'name':name, 'lat':52.1, 'lon':8.5, 'art':'repeater', 'zuletzt':time.time()*1000}


class ReferenceTests(unittest.TestCase):
    def test_external_nodes_never_marked_verified(self):
        n=next(iter(reference.normalize_nodes([entry('AABBCC')]).values()))
        self.assertFalse(n['verified'])
        self.assertEqual(n['source'],'reference')
        self.assertEqual(n['position_source'],'reference')

    def test_reject_bad_coordinates_identity_and_empty_catalog(self):
        good=entry('AABBCC')
        bad=[dict(good,lat=float('nan')),dict(good,lon=181),dict(good,id='bad'),dict(good,lat=True)]
        self.assertEqual(len(reference.normalize_nodes([good]+bad)),1)
        with self.assertRaises(ValueError):reference.normalize_nodes(bad)

    def test_cache_survives_reload_and_does_not_restore_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'reference.json'
            path.write_text(json.dumps({'fetched_at':time.time(),'nodes':[entry('AABBCC')],'messages':['not imported']}))
            nodes,stamp=reference.load_cache(path)
            self.assertEqual(len(nodes),1)
            self.assertGreater(stamp,0)
            self.assertNotIn('messages',next(iter(nodes.values())))
            path.write_text('[]')
            with self.assertRaises(ValueError):reference.load_cache(path)


class RouteEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.patch=patch.object(app,'DB_PATH',Path(self.tmp.name)/'test.sqlite')
        self.patch.start()
        self.b=app.Board()
    def tearDown(self):
        self.b.db.close();self.patch.stop();self.tmp.cleanup()

    def test_reference_resolves_existing_packets_without_importing_any(self):
        b=self.b
        b.receive({'v':1,'type':'heartbeat','boot':1,'seq':0,'node':app.NODE_ID,'uptime_ms':1,'dropped':0,'queued':0})
        b.receive({'v':1,'type':'packet','boot':1,'seq':1,'ts':0,'uptime_ms':2,'dir':'rx','rssi':-100,'snr':1,'raw':'1582AABBCC1122331234'})
        row=b.db.execute('SELECT * FROM packets').fetchone()
        self.assertEqual(len(b.decorate(row)['route_info']['segments']),0)
        b.catalog=reference.normalize_nodes([entry('AABBCC'),entry('112233'),entry('445566')]);b.rebuild_node_index()
        self.assertEqual(len(b.decorate(row)['route_info']['segments']),2)
        self.assertEqual(b.db.execute('SELECT COUNT(*) FROM packets').fetchone()[0],1)
        self.assertEqual(len(b.visible_nodes()),3)  # two observed + own; unrelated catalogue node hidden
        self.assertEqual(b.coverage([row])['resolved'],2)
        b.db.close();self.b=app.Board()
        self.assertEqual(set(self.b.observed),{'AABBCC','112233'})

    def test_radio_coordinates_override_reference_and_missing_gps_is_labeled(self):
        b=self.b;b.catalog=reference.normalize_nodes([entry('AABBCC')]);key=next(iter(b.catalog))
        b.nodes[key]={'id':key,'lat':53,'lon':9,'name':'Funk','verified':True,'source':'radio'};b.rebuild_node_index()
        self.assertEqual(b.route_nodes[key]['lat'],53)
        self.assertEqual(b.route_nodes[key]['position_source'],'radio')
        b.nodes[key].update(lat=None,lon=None);b.rebuild_node_index()
        self.assertEqual(b.route_nodes[key]['lat'],52.1)
        self.assertEqual(b.route_nodes[key]['name'],'Funk')
        self.assertTrue(b.route_nodes[key]['verified'])
        self.assertEqual(b.route_nodes[key]['position_source'],'reference')

    def test_multiple_regional_candidates_prevent_drawing(self):
        b=self.b;b.catalog=reference.normalize_nodes([entry('AABBCC'),entry('AABBDD')]);b.rebuild_node_index()
        b.remember_path(['AABB'],time.time())
        r=resolve_route({'route':'flood','path':['AABB']},b.route_nodes,app.NODE_ID,'rx',b.node_index)
        self.assertEqual(r['hops'][0]['state'],'ambiguous')
        self.assertEqual(r['segments'],[])
        self.assertEqual(len(b.visible_nodes()),1)

    def test_radius_resolves_local_candidate_but_hides_distant_hop_and_advert(self):
        b=self.b
        far=dict(entry('E80F00','Distant'),lat=-40.8794,lon=175.047)
        near=entry('E80F11','Local')
        b.catalog=reference.normalize_nodes([far,near]);b.rebuild_node_index()
        b.remember_path(['E80F00','E80F'],time.time())
        b.nodes[far['id']]=dict(b.catalog[far['id']],last_rx=time.time())
        b.rebuild_node_index()
        self.assertEqual({n['id'] for n in b.visible_nodes()},{app.NODE_ID,near['id']})
        self.assertEqual(len(b.node_index['E80F']),1)
        r=resolve_route({'route':'flood','path':['E80F']},b.route_nodes,app.NODE_ID,'rx',b.node_index)
        self.assertEqual(r['hops'][0]['state'],'probable')
        self.assertEqual(r['hops'][0]['node']['id'],near['id'])
        self.assertTrue(r['segments'][0]['probable'])
        r=resolve_route({'route':'flood','path':['E80F00']},b.route_nodes,app.NODE_ID,'rx',b.node_index)
        self.assertEqual(r['hops'][0]['state'],'out_of_range')
        self.assertEqual(r['segments'],[])
        self.assertIn(far['id'],b.route_nodes)

    def test_unknown_location_cannot_be_excluded_as_distant(self):
        b=self.b
        b.catalog=reference.normalize_nodes([entry('AABB00'),dict(entry('AABB11'),lat=None,lon=None)])
        b.rebuild_node_index();b.remember_path(['AABB'],time.time())
        r=resolve_route({'route':'flood','path':['AABB']},b.route_nodes,app.NODE_ID,'rx',b.node_index)
        self.assertEqual(r['hops'][0]['state'],'ambiguous')
        self.assertEqual(len(b.visible_nodes()),1)

    def test_map_requires_rx_evidence_and_respects_period(self):
        b=self.b
        b.catalog=reference.normalize_nodes([entry('AABBCC'),entry('112233'),entry('445566')])
        b.nodes['778899'+'0'*58]={'id':'778899'+'0'*58,'name':'Old metadata','lat':52,'lon':8,'source':'radio','verified':True}
        b.rebuild_node_index()
        b.receive({'v':1,'type':'heartbeat','boot':1,'seq':0,'node':app.NODE_ID,'uptime_ms':1,'dropped':0,'queued':0})
        packet={'v':1,'type':'packet','boot':1,'seq':1,'ts':0,'uptime_ms':2,'dir':'tx','rssi':None,'snr':None,'raw':'1581AABBCC1234'}
        b.receive(packet)
        self.assertEqual([n['id'] for n in b.visible_nodes()],[app.NODE_ID])
        packet.update(seq=2,dir='rx');b.receive(packet)
        external=[n for n in b.visible_nodes() if n['id']!=app.NODE_ID]
        self.assertEqual(len(external),1)
        self.assertEqual(external[0]['observation']['kind'],'rx_hop')
        b.observed['AABBCC']=time.time()-7200
        self.assertEqual(len(b.visible_nodes('hour')),1)
        self.assertEqual(len(b.visible_nodes('day')),2)
        b.observed['AABBCC']=time.time()-8*86400
        self.assertEqual(len(b.visible_nodes('all')),1)

    def test_received_advert_visibility_expires_without_losing_metadata(self):
        b=self.b;key='AABBCC'+'0'*58
        b.nodes[key]={'id':key,'lat':52,'lon':8,'name':'Heard','verified':True,'source':'radio','last_rx':time.time()}
        b.rebuild_node_index()
        visible={n['id']:n for n in b.visible_nodes()}
        self.assertEqual(visible[key]['observation']['kind'],'received_advert')
        b.nodes[key]['last_rx']=time.time()-7200
        self.assertNotIn(key,{n['id'] for n in b.visible_nodes('hour')})
        self.assertIn(key,{n['id'] for n in b.visible_nodes('day')})
        self.assertIn(key,b.route_nodes)

    def test_migration_removes_legacy_tx_hops(self):
        b=self.b
        b.db.execute("DELETE FROM meta WHERE key='rx_visibility_v2'")
        b.db.execute('INSERT INTO observed_hashes VALUES(?,?)',('AABBCC',time.time()))
        b.db.commit();b.db.close();self.b=app.Board()
        self.assertEqual(self.b.observed,{})

class SourcePriorityTests(unittest.TestCase):
    def test_primary_wins_and_secondary_fills_missing_positions(self):
        primary=reference.normalize_nodes([entry('AABBCC','Offiziell')],'meshcore')
        secondary=reference.normalize_nodes([dict(entry('AABBCC','MAX'),lat=50),entry('112233','Nur MAX')])
        key=next(iter(primary));merged=reference.merge_catalogs(primary,secondary)
        self.assertEqual(merged[key]['name'],'Offiziell');self.assertEqual(merged[key]['lat'],52.1)
        self.assertEqual(merged[key]['reference_name'],'MeshCore');self.assertEqual(len(merged),2)
        primary[key].update(lat=None,lon=None)
        merged=reference.merge_catalogs(primary,secondary)
        self.assertEqual(merged[key]['name'],'Offiziell');self.assertEqual(merged[key]['lat'],50)
        self.assertEqual(merged[key]['reference_name'],'DM0MAX')
        self.assertIsNone(primary[key]['lat'])

    def test_official_format_and_cache_preserve_source(self):
        raw={'pk':bytes.fromhex('AABBCC'+'0'*58),'t':2,'n':'Offiziell','lat':52,'lon':8,'la':time.time()}
        node=reference.official_node(raw)
        self.assertEqual(node['reference_name'],'MeshCore');self.assertFalse(node['verified'])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'reference-meshcore.json';reference.save_cache(path,{node['id']:node},time.time())
            cached,_=reference.load_cache(path,'meshcore')
            self.assertEqual(cached[node['id']]['reference_name'],'MeshCore')
        self.assertIsNone(reference.official_node(dict(raw,pk=b'bad')))


class SourceRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_failure_keeps_own_cache_and_refreshes_other_source(self):
        from unittest.mock import AsyncMock
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);primary=reference.normalize_nodes([entry('AABBCC','Official')],'meshcore')
            reference.save_cache(d/'reference-meshcore.json',primary,time.time()-7200)
            c=reference.ReferenceCatalog(d)
            secondary=reference.normalize_nodes([entry('AABBCC','MAX'),entry('112233')])
            with patch.object(reference,'fetch_official',AsyncMock(side_effect=OSError('offline'))),patch.object(reference,'fetch_catalog',AsyncMock(return_value=(secondary,time.time()))):
                self.assertTrue(await c.refresh())
            self.assertEqual(c.merged()[next(iter(primary))]['name'],'Official')
            self.assertEqual(len(c.merged()),2)
            self.assertEqual(c.status()[0]['error'],'offline')
            self.assertIsNone(c.status()[1]['error'])

    async def test_streamed_messagepack_and_truncation_keep_cache_intact(self):
        import msgpack
        raw={'pk':bytes.fromhex('AABBCC'+'0'*58),'t':2,'n':'Official','lat':52,'lon':8,'la':msgpack.Timestamp(int(time.time()))}
        blob=msgpack.packb([raw],use_bin_type=True)
        class Response:
            def __init__(self,data):self.data=data;self.content=self
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            def raise_for_status(self):pass
            async def iter_chunked(self,size):
                for i in range(0,len(self.data),3):yield self.data[i:i+3]
        class Session:
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            def get(self,url):return Response(blob)
        with tempfile.TemporaryDirectory() as tmp,patch.object(reference.aiohttp,'ClientSession',return_value=Session()):
            path=Path(tmp)/'official.json'
            nodes,_=await reference.fetch_official(path)
            self.assertEqual(len(nodes),1)
            saved=path.read_bytes();blob=blob[:-5]
            with self.assertRaises(ValueError):await reference.fetch_official(path)
            self.assertEqual(path.read_bytes(),saved)
