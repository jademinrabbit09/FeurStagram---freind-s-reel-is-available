"""Download a hash-pinned official CLI; no Instagram APK is downloaded."""
import re
from pathlib import Path
import sys
import urllib.request
if __package__ in (None,''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from scripts.personal.common import ROOT, check_cli
from scripts.personal.policy import config, require, sha256


def fetch_library():
    name = 'morphe-patches-library-1.2.0.jar'
    digest = '06b7de07067ba7126010565bcf6e4d7d017beaefa1d5be63bdc13bae5202bded'
    target = ROOT/'tools'/name
    target.parent.mkdir(exist_ok=True)
    if not target.exists():
        url = f'https://github.com/MorpheApp/morphe-patches-library/releases/download/v1.2.0/{name}'
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read(32*1024*1024)
        import hashlib
        require(hashlib.sha256(data).hexdigest() == digest, 'Unexpected Morphe helper library')
        with target.open('xb') as dest:
            dest.write(data)
    require(sha256(target) == digest, 'Morphe helper library SHA256 mismatch')
    return target


def fetch():
    c = config(); version = c['cli']['version']
    require(re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version), 'Invalid pinned CLI version')
    folder = ROOT/'tools'; folder.mkdir(exist_ok=True)
    target = folder/f'morphe-desktop-{version}-all.jar'
    if target.exists():
        return check_cli(target)
    url = f'https://github.com/MorpheApp/morphe-desktop/releases/download/v{version}/{target.name}'
    temporary = target.with_suffix('.part')
    require(temporary.resolve().is_relative_to(folder.resolve()), 'Download path escaped tool cache')
    try:
        with urllib.request.urlopen(url,timeout=60) as source, temporary.open('wb') as dest:
            size = 0
            while chunk := source.read(1024*1024):
                size += len(chunk); require(size <= 512*1024*1024, 'Unexpected CLI download size')
                dest.write(chunk)
        require(sha256(temporary) == c['cli']['sha256'], 'Downloaded CLI hash is not the pinned official hash')
        temporary.replace(target)
    finally:
        if temporary.exists(): temporary.unlink()
    return target


if __name__ == '__main__':
    print(f'Verified CLI: {fetch()}')
    print(f'Verified library: {fetch_library()}')
