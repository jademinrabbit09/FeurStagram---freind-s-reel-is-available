"""Replace personal class families while preserving the official Clone's patched bridges."""
from pathlib import Path
import re
import shutil
from zipfile import ZipFile

from scripts.personal.common import ROOT, check_cli, java_tool, run
from scripts.personal.policy import SHA40, SHA256, require, sha256

EXTENSION_DIR = 'extensions/extension/src/main/java/com/feurstagram/extension'
PERSONAL_REPLACEMENTS = ('Config', 'DebugBridge', 'ProfileSettingsButton', 'Settings')


def prepare_overlay(apk, expected_digest, cli, working, java_home=None, *, upstream_commit):
    apk = Path(apk).resolve()
    cli = check_cli(cli)
    working = Path(working).resolve()
    require(SHA256.fullmatch(expected_digest) and sha256(apk) == expected_digest,
            'Official clone APK does not match the verified digest')
    require(SHA40.fullmatch(upstream_commit), 'Overlay needs the exact upstream source commit')
    changed = run(['git', 'diff', '--name-only', '--diff-filter=DMRT', upstream_commit,
                   'HEAD', '--', EXTENSION_DIR]).splitlines()
    allowed = {f'{EXTENSION_DIR}/{name}.java' for name in PERSONAL_REPLACEMENTS}
    require(set(changed) <= allowed, 'Overlay would lose personal changes outside its reviewed classes')
    working.mkdir(parents=True, exist_ok=False)
    output = run([java_tool('java', java_home), '-Xmx4g', f'-Djava.io.tmpdir={working}',
                  '-cp', cli, ROOT/'tests/ExtractCloneDexReplacements.java', apk, working, *PERSONAL_REPLACEMENTS])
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


def verify_preserved_overlay(original, candidate, cli, working, java_home=None):
    """Verify official extension methods against the signed candidate itself."""
    output = run([java_tool('java', java_home), '-Xmx4g', f'-Djava.io.tmpdir={working}',
                  '-cp', check_cli(cli), ROOT/'tests/InspectPreservedCloneExtension.java',
                  original, candidate, *PERSONAL_REPLACEMENTS])
    print(output.strip())
