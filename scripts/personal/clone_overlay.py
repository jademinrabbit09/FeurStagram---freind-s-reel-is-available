"""Replace an official Clone's existing extension instead of merging duplicate methods."""
from pathlib import Path
import re
import shutil
from zipfile import ZipFile

from scripts.personal.common import ROOT, check_cli, java_tool, run
from scripts.personal.policy import SHA256, require, sha256


def prepare_overlay(apk, expected_digest, cli, working, java_home=None):
    apk = Path(apk).resolve()
    cli = check_cli(cli)
    working = Path(working).resolve()
    require(SHA256.fullmatch(expected_digest) and sha256(apk) == expected_digest,
            'Official clone APK does not match the verified digest')
    working.mkdir(parents=True, exist_ok=False)
    output = run([java_tool('java', java_home), '-Xmx4g', f'-Djava.io.tmpdir={working}',
                  '-cp', cli, ROOT/'tests/ExtractCloneDexReplacements.java', apk, working])
    replacements = {file.name: file for file in working.glob('classes*.dex')
                    if re.fullmatch(r'classes[0-9]*\.dex', file.name)}
    require(bool(replacements), 'Official clone extension was not replaced')
    destination = working/'overlay-input.apk'
    with ZipFile(apk) as source, ZipFile(destination, 'x') as target:
        entries = source.infolist()
        names = {entry.filename for entry in entries}
        require(len(names) == len(entries) and replacements.keys() <= names, 'Ambiguous clone APK ZIP')
        for entry in entries:
            if entry.filename in replacements:
                target.write(replacements[entry.filename], entry.filename, compress_type=entry.compress_type)
            else:
                with source.open(entry) as rd, target.open(entry, 'w', force_zip64=False) as wr:
                    shutil.copyfileobj(rd, wr, 1024 * 1024)
    require(sha256(apk) == expected_digest, 'Original clone APK changed during preparation')
    print(output.strip())
    return destination
