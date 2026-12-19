#!/usr/bin/env python3
"""Install only this application's egress rules; never flush other firewall tables."""
import ipaddress
import json
from pathlib import Path
import pwd
import subprocess

config = json.loads(Path('/etc/meshcore-device-guard.json').read_text())
address = ipaddress.ip_address(config['address'])
port = config['port']
if type(port) is not int or not 1 <= port <= 65535:
    raise ValueError('Invalid collector port')
uid = pwd.getpwnam('meshcore').pw_uid
if uid == 0:
    raise ValueError('Web service must not run as root')
family = 'ip' if address.version == 4 else 'ip6'
exists = subprocess.run(['/usr/sbin/nft', 'list', 'table', 'inet', 'meshcore_device_guard'],
                        capture_output=True).returncode == 0
rules = ('delete table inet meshcore_device_guard\n' if exists else '') + f'''table inet meshcore_device_guard {{
 chain output {{
  type filter hook output priority -5; policy accept;
  meta skuid {uid} {family} daddr {address} tcp dport {port} counter accept
  meta skuid {uid} {family} daddr {address} counter reject
 }}
}}
'''
subprocess.run(['/usr/sbin/nft', '-c', '-f', '-'], input=rules, text=True, check=True)
subprocess.run(['/usr/sbin/nft', '-f', '-'], input=rules, text=True, check=True)
