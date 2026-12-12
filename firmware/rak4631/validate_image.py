import pathlib,struct,json,sys,zipfile
p=pathlib.Path(sys.argv[1])
b=(p/'firmware.uf2').read_bytes();addresses=[]
assert len(b)%512==0
for off in range(0,len(b),512):
 block=b[off:off+512]
 magic1,magic2,flags,addr,size,no,total,family=struct.unpack('<8I',block[:32])
 assert (magic1,magic2)==(0x0A324655,0x9E5D5157)
 assert family==0xADA52840 and flags & 0x2000
 assert 0x26000<=addr and addr+size<=0xED000
 assert struct.unpack('<I',block[-4:])[0]==0x0AB16F30
 addresses.append((addr,addr+size))
assert min(a for a,b in addresses)==0x26000
print('UF2 application range:',hex(min(a for a,b in addresses)),hex(max(b for a,b in addresses)),'; config starts at 0xed000; no overlap')
if (p/'firmware.zip').exists():
 with zipfile.ZipFile(p/'firmware.zip') as z:
  m=json.loads(z.read('manifest.json'))['manifest']
  assert 'application' in m and 'bootloader' not in m and 'softdevice' not in m
  assert m['application']['init_packet_data']['softdevice_req']==[182]
  assert len(z.read(m['application']['bin_file']))<=0xED000-0x26000
  print('ZIP: application-only, SoftDevice requirement matches original firmware')
else: raise SystemExit('DFU package not ready')
