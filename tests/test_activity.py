import json
import time
import unittest
from activity import Activity
from radio_stats import RadioStats

class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.nodes={key:{'id':key,'name':key,'lat':52+i,'lon':8} for i,key in enumerate(['AA00','BB00','CC00'])}
        self.index={k[:2]:[v] for k,v in self.nodes.items()}
        self.a=Activity(self.nodes,self.index,'CC00')
    def row(self,path,direction='rx',route='flood',origin=None):return {'received':10,'direction':direction,'data':json.dumps({'path':path,'route':route,'origin':origin})}
    def test_rx_only_and_repeated_path_counts_edge_once(self):
        self.a.add(self.row(['AA','BB','AA','BB']))
        self.a.add(self.row(['AA','BB'],'tx'))
        self.a.add(self.row(['AA','BB']))
        result=self.a.finish('hour',20)
        self.assertEqual(result['rx_packets'],2)
        self.assertEqual(result['edge_count'],2)
        self.assertEqual([e['count'] for e in result['edges']],[2,2])
        self.assertEqual(result['neighbors'][0]['id'],'BB00')
        self.assertEqual(result['neighbors'][0]['count'],2)
    def test_unknown_and_direct_do_not_invent_edges_or_neighbors(self):
        self.a.add(self.row(['AA','FF']))
        self.a.add(self.row(['AA','BB'],route='direct'))
        result=self.a.finish('day',20)
        self.assertEqual(result['edges'],[]);self.assertEqual(result['neighbors'],[])
        self.assertEqual(result['rx_packets'],2)
    def test_colliding_last_hop_is_not_neighbor(self):
        self.nodes['AA00']['lat']=53.5
        self.index['AA'].append({'id':'AA99','name':'collision','lat':54,'lon':9})
        self.a.add(self.row(['AA']))
        self.assertEqual(self.a.finish('hour',20)['neighbors'],[])
    def test_zero_hop_signed_advert_counts_sender(self):
        self.a.add(self.row([],origin='AA00'))
        self.assertEqual(self.a.finish('hour',20)['neighbors'][0]['id'],'AA00')

    def test_snr_is_assigned_only_to_last_hop_with_signed_values(self):
        first=self.row(['AA','BB']);p=json.loads(first['data']);p.update(snr=-10,rssi=-110);first['data']=json.dumps(p);self.a.add(first)
        second=self.row(['AA','BB']);second['received']=20;p.update(snr=-2,rssi=-90);second['data']=json.dumps(p);self.a.add(second)
        ns=self.a.finish('hour',30)['neighbors']
        self.assertEqual(len(ns),1);n=ns[0]
        self.assertEqual(n['id'],'BB00');self.assertEqual(n['snr_samples'],2)
        self.assertEqual(n['probable_count'],2)
        self.assertEqual(n['snr_avg'],-6);self.assertEqual(n['snr_min'],-10)
        self.assertEqual(n['snr_last'],-2);self.assertEqual(n['rssi_avg'],-100)
    def test_missing_snr_does_not_become_zero(self):
        self.a.add(self.row(['BB']))
        self.assertIsNone(self.a.finish('hour',20)['neighbors'][0]['snr_avg'])

    def test_distant_last_hop_has_no_snr_or_bridge_to_receiver(self):
        self.nodes['BB00'].update(lat=-40.8794,lon=175.047)
        row=self.row(['AA','BB']);p=json.loads(row['data']);p.update(snr=-7,rssi=-110)
        row['data']=json.dumps(p);self.a.add(row)
        result=self.a.finish('hour',20)
        self.assertEqual(result['neighbors'],[])
        self.assertEqual(result['edges'],[])
        self.assertEqual(result['rx_packets'],1)
        self.assertEqual(result['radius_km'],1000)

    def test_radius_boundary_and_signed_origin(self):
        import math
        from decoder import distance_km
        home=self.nodes['CC00'];home.update(lat=0,lon=8)
        self.nodes['AA00'].update(lat=math.degrees(999.9/6371.0088),lon=8)
        self.nodes['BB00'].update(lat=math.degrees(1000.1/6371.0088),lon=8)
        self.a.add(self.row([],origin='AA00'))
        self.a.add(self.row([],origin='BB00'))
        ns=self.a.finish('all',20)['neighbors']
        self.assertEqual([n['id'] for n in ns],['AA00'])
        self.assertAlmostEqual(ns[0]['distance_km'],999.9)
        self.assertIsNone(distance_km({'lat':None,'lon':None},home))

class RadioStatsTests(unittest.TestCase):
    def test_interval_and_reset(self):
        r=RadioStats();r.record({'tx_air_secs':10,'rx_air_secs':20},1,1000)
        self.assertIsNone(r.current['tx_percent'])
        r.record({'tx_air_secs':16,'rx_air_secs':32},1,1060)
        self.assertEqual(r.current['tx_percent'],10)
        self.assertEqual(r.current['rx_percent'],20)
        r.record({'tx_air_secs':1,'rx_air_secs':1},1,1120)
        self.assertIsNone(r.current['tx_percent'])
        r.record({'tx_air_secs':7,'rx_air_secs':7},2,1180)
        self.assertIsNone(r.current['tx_percent'])
    def test_long_gap_is_not_live_rate(self):
        r=RadioStats();r.record({'tx_air_secs':10,'rx_air_secs':20},1,1000)
        r.record({'tx_air_secs':16,'rx_air_secs':32},1,1600)
        self.assertIsNone(r.current['tx_percent'])
        self.assertTrue(r.status()['stale'])
