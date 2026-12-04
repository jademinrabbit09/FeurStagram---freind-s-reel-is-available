"""Read APK identity with Android SDK tools and require one verified v2+ signer."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.personal.policy import PolicyError, SHA256, config, require

ANDROID_ATTRIBUTE = r'\bA: (?:android:|http://schemas\.android\.com/apk/res/android:)'


def parse_badging(output: str) -> dict:
    lines = [line for line in output.splitlines() if line.startswith('package:')]
    require(len(lines) == 1, 'Missing or ambiguous APK package badging')
    fields = dict(re.findall(r"([A-Za-z][A-Za-z0-9]*)='([^']*)'", lines[0]))
    require(bool(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+', fields.get('name', ''))),
            'Malformed APK package name')
    require(bool(re.fullmatch(r'[0-9]+', fields.get('versionCode', ''))), 'Malformed APK versionCode')
    require(bool(fields.get('versionName')), 'Missing APK versionName')
    return {'package': fields['name'], 'versionCode': int(fields['versionCode']),
            'versionName': fields['versionName'], 'isSplit': bool(fields.get('split'))}


def _string_attribute(line: str, name: str):
    match = re.search(ANDROID_ATTRIBUTE + re.escape(name) + r'(?:\([^)]*\))?=(.*)', line)
    if not match:
        return None
    value = re.match(r'\s*("(?:[^"\\]|\\.)*")', match.group(1))
    require(value is not None, f'Personal metadata {name} must be a literal string')
    try:
        return json.loads(value.group(1))
    except ValueError as error:
        raise PolicyError(f'Invalid SDK metadata string: {name}') from error


def parse_manifest_markers(output: str) -> dict:
    """Only direct application meta-data is authoritative; resources fail closed."""
    stack = []
    records = []
    active = None
    applications = 0
    for line in output.splitlines():
        element = re.match(r'^(\s*)E: ([^\s(]+)', line)
        if element:
            depth = len(element.group(1))
            while stack and stack[-1][0] >= depth:
                stack.pop()
            name = element.group(2)
            if name == 'application' and stack and stack[-1][1] == 'manifest':
                applications += 1
            active = {} if name == 'meta-data' and stack and stack[-1][1] == 'application' else None
            if active is not None:
                records.append(active)
            stack.append((depth, name))
        elif active is not None:
            # Other application's attributes can be integer values; only personal
            # entries are inspected below, after both attributes have been seen.
            for name in ('name', 'value'):
                match = re.search(ANDROID_ATTRIBUTE + name + r'(?:\([^)]*\))?=(.*)', line)
                if match:
                    require(name not in active, 'Duplicate APK metadata attribute')
                    active[name] = match.group(1)
    require(applications == 1, 'Missing or ambiguous APK application manifest')
    markers = {}
    for item in records:
        raw_name = item.get('name', '')
        if 'feur.personal.' not in raw_name:
            continue
        name = _string_attribute('A: android:name=' + raw_name, 'name')
        require(name is not None and name.startswith('feur.personal.'), 'Malformed personal metadata name')
        require(name not in markers, f'Duplicate personal APK metadata: {name}')
        require('value' in item, f'Missing personal APK metadata value: {name}')
        value = _string_attribute('A: android:value=' + item['value'], 'value')
        require(isinstance(value, str) and bool(value), f'Empty personal APK metadata: {name}')
        markers[name] = value
    return markers


def parse_signer_output(output: str, expected: str | None = None) -> str:
    require('DOES NOT VERIFY' not in output and re.search(r'^Verifies\s*$', output, re.M),
            'SDK did not verify APK signature')
    require(bool(re.search(r'^Verified using v(?:2|3|3\.1) scheme[^\n]*: true\s*$', output, re.M)),
            'APK must have a verified v2 or newer signature')
    counts = re.findall(r'^Number of signers: ([0-9]+)\s*$', output, re.M)
    signers = re.findall(r'^Signer #([0-9]+) certificate SHA-256 digest: ([^\r\n]+)', output, re.M)
    require(counts == ['1'] and len(signers) == 1 and signers[0][0] == '1',
            'APK must have exactly one certificate signer')
    digest = signers[0][1].strip().replace(':', '').lower()
    require(bool(SHA256.fullmatch(digest)), 'Malformed APK signer SHA256')
    if expected is not None:
        require(digest == expected, 'APK signing certificate changed')
    return digest


def sdk_tools(sdk=None) -> dict:
    sdk = sdk or os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT')
    require(sdk is not None, 'Android SDK required: --sdk or ANDROID_HOME/ANDROID_SDK_ROOT')
    sdk = Path(sdk).expanduser().resolve()
    root = sdk / 'build-tools'
    candidates = [item for item in root.iterdir() if item.is_dir() and re.fullmatch(r'[0-9]+(?:\.[0-9]+){2}', item.name)] if root.is_dir() else []
    candidates.sort(key=lambda item: tuple(map(int, item.name.split('.'))), reverse=True)
    if (root / '36.0.0').is_dir():
        candidates.insert(0, root / '36.0.0')
    suffix = '.exe' if os.name == 'nt' else ''
    for folder in candidates:
        result = {'aapt2': folder / ('aapt2' + suffix), 'zipalign': folder / ('zipalign' + suffix),
                  'apksigner': folder / 'lib/apksigner.jar', 'buildTools': folder}
        if all(result[key].is_file() for key in ('aapt2', 'zipalign', 'apksigner')):
            return result
    raise PolicyError('Android SDK build-tools with aapt2, zipalign and apksigner.jar are required')


def inspect_apk(apk: Path, sdk=None, java_home=None, verify_signature=True) -> dict:
    """Public publication interface. Signature verification is optional for base inputs only."""
    from scripts.personal.common import java_tool, run
    apk = Path(apk).resolve()
    require(apk.is_file() and apk.suffix.lower() == '.apk', 'Input must be a local APK file')
    tools = sdk_tools(sdk)
    metadata = parse_badging(run([str(tools['aapt2']), 'dump', 'badging', str(apk)]))
    xml = run([str(tools['aapt2']), 'dump', 'xmltree', '--file', 'AndroidManifest.xml', str(apk)])
    metadata['markers'] = parse_manifest_markers(xml)
    metadata['usesSplits'] = bool(re.search(r'^\s*E: uses-split\b', xml, re.M))
    metadata['hasPersonalMetadata'] = 'feur.personal.' in xml
    metadata['signerSha256'] = None
    if verify_signature:
        require(not metadata['isSplit'] and not metadata['usesSplits'], 'Published APK must be a single base/universal archive')
        output = run([java_tool('java', java_home), '-jar', str(tools['apksigner']),
                      'verify', '--verbose', '--print-certs', str(apk)])
        metadata['signerSha256'] = parse_signer_output(output, config()['signer_sha256'])
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apk', type=Path, required=True)
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--java-home', type=Path)
    args = parser.parse_args()
    print(json.dumps(inspect_apk(args.apk, args.sdk, args.java_home), indent=2))


if __name__ == '__main__':
    try:
        main()
    except (PolicyError, OSError) as error:
        print(f'APK verification stopped: {error}', file=sys.stderr)
        sys.exit(1)
