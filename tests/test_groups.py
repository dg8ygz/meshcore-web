import hashlib,hmac,json,sqlite3,struct,unittest
from types import SimpleNamespace
from unittest.mock import patch
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
from groups import PUBLIC_KEY,group_content,groups_api,public_channels


def packet(text='Teststation: Hallo <script>alert(1)</script>',key=PUBLIC_KEY,path=b''):
    plain=struct.pack('<IB',1700000000,0)+text.encode()
    plain+=b'\0'*((-len(plain))%16)
    enc=Cipher(algorithms.AES(key),modes.ECB()).encryptor()
    ciphertext=enc.update(plain)+enc.finalize()
    payload=hashlib.sha256(key).digest()[:1]+hmac.digest(key.ljust(32,b'\0'),ciphertext,'sha256')[:2]+ciphertext
    return (bytes([0x15,len(path)])+path+payload).hex()


class GroupDecodeTests(unittest.TestCase):
    def test_public_and_path_changes(self):
        for path in (b'',b'\xaa\xbb'):
            value=group_content(packet(path=path),(('Public',PUBLIC_KEY),))
            self.assertEqual(value['status'],'decoded');self.assertEqual(value['channel'],'Public')
            self.assertEqual(value['sender'],'Teststation');self.assertIn('<script>',value['text'])
            self.assertEqual(value['sent_at'],1700000000)
    def test_unknown_channel_and_bad_mac_never_show_plaintext(self):
        raw=packet(key=b'x'*16)
        self.assertEqual(group_content(raw,(('Public',PUBLIC_KEY),))['status'],'encrypted')
        corrupt=bytearray.fromhex(packet());corrupt[3]^=1
        value=group_content(corrupt.hex(),(('Public',PUBLIC_KEY),))
        self.assertEqual(value['status'],'encrypted');self.assertIsNone(value['text'])
    def test_truncated_packets(self):
        for raw in ('','zz','1500','150011abcd','1100abcd'):
            self.assertEqual(group_content(raw,())['status'],'invalid')
    def test_hashtag_requires_explicit_public_name(self):
        with patch.dict('os.environ',{'MESHCORE_PUBLIC_CHANNELS':'#test, #test,invalid'}):
            channels=public_channels();self.assertEqual(len(channels),2)
            value=group_content(packet(key=hashlib.sha256(b'#test').digest()[:16]),channels)
            self.assertEqual(value['channel'],'#test')


class ChannelCapacityTests(unittest.TestCase):
    def test_public_channel_list_is_not_truncated_at_32(self):
        names=[f'#channel{i}' for i in range(86)]
        with patch.dict('os.environ',{'MESHCORE_PUBLIC_CHANNELS':','.join(names)}):
            channels=public_channels()
        self.assertEqual(len(channels),87)
        self.assertEqual(channels[-1][0],names[-1])
        value=group_content(packet(key=hashlib.sha256(names[-1].encode()).digest()[:16]),channels)
        self.assertEqual(value['channel'],names[-1])
    def test_capacity_stays_bounded(self):
        with patch.dict('os.environ',{'MESHCORE_PUBLIC_CHANNELS':','.join(f'#channel{i}' for i in range(200))}):
            self.assertEqual(len(public_channels()),128)


class GroupApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row
        self.db.execute('CREATE TABLE packets(id INTEGER PRIMARY KEY,hash TEXT,kind INTEGER,received REAL,direction TEXT,data TEXT)')
        for i,key,kind,direction in [(1,'a',5,'rx'),(2,'a',5,'tx'),(3,'b',5,'rx'),(4,'c',4,'rx')]:
            self.db.execute('INSERT INTO packets VALUES (?,?,?,?,?,?)',(i,key,kind,1000+i,direction,json.dumps({'raw':packet(),'path':[],'rssi':-100,'snr':2})))
        app=web.Application();app['board']=SimpleNamespace(db=self.db,status=lambda:{'healthy':True})
        app.router.add_get('/api/groups',groups_api)
        self.client=TestClient(TestServer(app));await self.client.start_server()
    async def asyncTearDown(self):await self.client.close();self.db.close()
    async def test_grouping_and_snapshot_pagination(self):
        r=await self.client.get('/api/groups?period=all&limit=1');data=await r.json()
        self.assertEqual(data['total_messages'],2);self.assertEqual(data['total_copies'],3)
        self.assertEqual(data['messages'][0]['hash'],'b')
        self.db.execute('INSERT INTO packets SELECT 5,hash,kind,1005,direction,data FROM packets WHERE id=1')
        r=await self.client.get('/api/groups?period=all&limit=1&snapshot=4&before='+str(data['next_before']));data=await r.json()
        self.assertEqual(data['messages'][0]['hash'],'a');self.assertEqual(data['messages'][0]['copies'],2)
        self.assertEqual(data['messages'][0]['rx'],1);self.assertEqual(data['messages'][0]['tx'],1)
        self.assertIsNone(data['next_before'])
    async def test_filters_and_invalid_parameters(self):
        r=await self.client.get('/api/groups?period=all&direction=tx');data=await r.json()
        self.assertEqual(data['total_copies'],1);self.assertEqual(data['messages'][0]['tx'],1)
        r=await self.client.get('/api/groups?period=hour');self.assertEqual((await r.json())['messages'],[])
        for query in ('limit=0','limit=101','before=99999999999999999999','snapshot=-1','period=oops','direction=oops'):
            r=await self.client.get('/api/groups?'+query);self.assertEqual(r.status,400)

    async def test_encrypted_hidden_before_pagination_and_totals(self):
        data=json.dumps({'raw':packet(key=b'x'*16),'path':[]})
        self.db.executemany('INSERT INTO packets VALUES (?,?,?,?,?,?)',
            [(5,'encrypted-a',5,1005,'rx',data),(6,'encrypted-b',5,1006,'rx',data)])
        r=await self.client.get('/api/groups?period=all&limit=1');page=await r.json()
        self.assertFalse(page['show_encrypted'])
        self.assertEqual(page['messages'][0]['hash'],'b')
        self.assertEqual(page['total_messages'],2);self.assertEqual(page['total_copies'],3)
        r=await self.client.get('/api/groups?period=all&limit=1&snapshot=6&before='+str(page['next_before']))
        page=await r.json();self.assertEqual(page['messages'][0]['hash'],'a');self.assertIsNone(page['next_before'])
        r=await self.client.get('/api/groups?period=all&show_encrypted=1');page=await r.json()
        self.assertTrue(page['show_encrypted']);self.assertEqual(page['total_messages'],4)
        self.assertEqual(page['total_copies'],5)
        self.assertEqual(sum(m['status']=='encrypted' for m in page['messages']),2)
        r=await self.client.get('/api/groups?show_encrypted=maybe');self.assertEqual(r.status,400)

    async def test_encrypted_only_gives_empty_readable_page(self):
        self.db.execute('UPDATE packets SET data=?',(json.dumps({'raw':packet(key=b'x'*16)}),))
        r=await self.client.get('/api/groups?period=all');page=await r.json()
        self.assertEqual(page['messages'],[]);self.assertEqual(page['total_messages'],0)
        self.assertEqual(page['total_copies'],0);self.assertIsNone(page['next_before'])

    async def test_group_filter_before_pagination_with_other_groups_and_encrypted(self):
        hashtag_key=hashlib.sha256(b'#test').digest()[:16]
        raw=packet(key=hashtag_key)
        unreadable=bytearray.fromhex(packet());unreadable[3]^=1
        for i,key,data in [(5,'test-a',raw),(6,'test-b',raw),(7,'unknown',unreadable.hex())]:
            self.db.execute('INSERT INTO packets VALUES (?,?,?,?,?,?)',(i,key,5,1000+i,'rx',json.dumps({'raw':data,'path':[]})))
        with patch.dict('os.environ',{'MESHCORE_PUBLIC_CHANNELS':'#test'}):
            r=await self.client.get('/api/groups',params={'period':'all','channel':'#test','limit':'1'})
            page=await r.json();self.assertEqual(page['channel'],'#test')
            self.assertEqual(page['total_messages'],2);self.assertEqual(page['total_copies'],2)
            self.assertEqual(page['messages'][0]['hash'],'test-b')
            self.assertEqual(page['group_counts'],{'Public':2,'#test':2})
            self.assertEqual(page['all_groups_total'],4)
            r=await self.client.get('/api/groups',params={'period':'all','channel':'#test','limit':'1','snapshot':str(page['snapshot']),'before':str(page['next_before'])})
            page=await r.json();self.assertEqual(page['messages'][0]['hash'],'test-a');self.assertIsNone(page['next_before'])
            r=await self.client.get('/api/groups?period=all&channel=Public&show_encrypted=1')
            page=await r.json();self.assertEqual(page['total_messages'],2)
            self.assertEqual(page['group_counts'],{'Public':2,'#test':2})
            self.assertEqual(page['all_groups_total'],5)
            self.assertTrue(all(m['channel']=='Public' and m['status']=='decoded' for m in page['messages']))
            r=await self.client.get('/api/groups?period=all&channel=Public&direction=tx')
            page=await r.json();self.assertEqual(page['total_copies'],1)
            self.assertEqual(page['group_counts'],{'Public':1,'#test':0})
            self.assertEqual(page['all_groups_total'],1)
            r=await self.client.get('/api/groups',params={'channel':'#missing'})
            self.assertEqual(r.status,400)
