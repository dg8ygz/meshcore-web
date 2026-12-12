#!/usr/bin/env python3
"""Fetch the pinned upstream, apply the public patch and build application images.

This never uploads to hardware. The destination must be new so an existing
checkout or a local configuration cannot be overwritten by accident.
"""
import argparse
import ipaddress
from pathlib import Path
import shutil
import subprocess

BASE = 'a2921870ce519bc05db29e1a8aa6d717ba19624c'
UPSTREAM = 'https://github.com/meshcore-dev/MeshCore.git'
ENVIRONMENT = 'RAK_4631_repeater_ethernet'

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collector-ip', type=ipaddress.IPv4Address,
                        help='IPv4 allowed on both TCP 23 and 5001; omitted = deny all')
    parser.add_argument('--directory', type=Path, default=Path('build/rak4631-stream2'))
    parser.add_argument('--pio', default='pio', help='PlatformIO executable, tested with 6.2.0')
    parser.add_argument('--prepare-only', action='store_true', help='Prepare source/configuration without compiling')
    args = parser.parse_args()
    if args.directory.exists():
        parser.error('Destination already exists; choose a fresh directory.')
    if args.collector_ip and (args.collector_ip.is_multicast or args.collector_ip.is_unspecified):
        parser.error('Collector must be a unicast IPv4 address.')
    pio = shutil.which(args.pio)
    if not pio:
        parser.error('PlatformIO executable not found.')
    pio = str(Path(pio).resolve())
    target = args.directory.resolve()
    target.mkdir(parents=True)
    def run(*command):
        subprocess.run(command, cwd=target, check=True)
    run('git', 'init', '-q')
    run('git', 'remote', 'add', 'origin', UPSTREAM)
    run('git', 'fetch', '--depth=1', 'origin', BASE)
    run('git', 'checkout', '--detach', 'FETCH_HEAD')
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=target, text=True).strip()
    if actual != BASE:
        raise RuntimeError('Unexpected upstream revision')
    patch = Path(__file__).resolve().with_name('stream2.patch')
    run('git', 'apply', '--check', str(patch))
    run('git', 'apply', str(patch))
    environment = ENVIRONMENT
    if args.collector_ip:
        environment += '_public'
        octets = str(args.collector_ip).replace('.', ',')
        (target / 'platformio.local.ini').write_text(
            f'[env:{environment}]\nextends = env:{ENVIRONMENT}\n'
            f'build_flags =\n  ${{env:{ENVIRONMENT}.build_flags}}\n'
            f'  -D MESHCORE_STREAM_CLIENT_IP={octets}\n')
    if args.prepare_only:
        print(f'Prepared {target}; environment: {environment}')
        return
    run(pio, 'run', '-e', environment, '-t', 'create_uf2')
    run(pio, 'run', '-e', environment)
    images = target / '.pio/build' / environment
    run('python3', str(Path(__file__).resolve().with_name('validate_image.py')), str(images))
    print(f'Images: {images}')
    print('No device was flashed.')

if __name__ == '__main__':
    main()
