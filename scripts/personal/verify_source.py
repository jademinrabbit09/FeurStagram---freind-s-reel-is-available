"""Source gates; Gradle and APK/phone verification remain distinct."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
if __package__ in (None,''):
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from scripts.personal.common import ROOT, run, java_tool, check_cli, git_head, source_dirty
from scripts.personal.policy import PolicyError, check_personal_sources, config, require, sha256

BUILD = ROOT/'build/personal'


def inspected_defaults(inventory):
    return [x['name'] for x in inventory['patches'] if x['default'] is True]


def inspect_bundle(mpp, cli, out, java_home=None):
    mpp, cli, out = Path(mpp).resolve(), check_cli(cli), Path(out).resolve()
    c = config(); out.parent.mkdir(parents=True,exist_ok=True)
    raw = out.with_suffix('.tsv')
    scratch = ROOT/'build/personal/tmp'; scratch.mkdir(parents=True,exist_ok=True)
    cp = os.pathsep.join([str(mpp),str(cli)])
    output = run([java_tool('java',java_home),f'-Djava.io.tmpdir={scratch}','-cp',cp,
                  ROOT/'tests/InspectPersonalBundle.java',mpp,raw,c['repository'],c['package_name'],
                  c['signer_sha256'],c['patch_version'],','.join(c['required_features'])])
    patches = []
    for line in raw.read_text(encoding='utf-8').splitlines():
        name, enabled, packages = line.split('\t')
        require(enabled in ('true','false'), 'Malformed compiled patch inventory')
        patches.append({'name':name,'default':enabled=='true','packages':packages.split(',')})
    required = set(c['required_personal_patches']) | set(c['required_upstream_patches'])
    for name in required:
        matches = [p for p in patches if p['name']==name]
        require(len(matches)==1 and matches[0]['default'],f'Compiled mandatory patch missing/disabled: {name}')
    result = {'schema':1,'sourceCommit':git_head(),'sourceDirty':source_dirty(),
              'mppSha256':sha256(mpp),'patches':patches,'personalExtension':True}
    out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(output.strip())
    return result


def build_gradle(java_home=None):
    # Gradle also supports credentials in the user's external gradle.properties.
    # A registry error still fails the command; CI checks its secret explicitly.
    require(not source_dirty(), 'Commit source before building a publishable candidate')
    gradlew = ROOT/('gradlew.bat' if os.name=='nt' else 'gradlew')
    # Execute a batch wrapper safely on Windows using its fixed repository filename.
    if os.name=='nt':
        command = ['cmd.exe','/c','gradlew.bat','--no-daemon',':patches:build',':patches:check']
    else:
        command = ['bash',str(gradlew),'--no-daemon',':patches:build',':patches:check']
    env = os.environ.copy()
    if java_home: env['JAVA_HOME']=str(java_home)
    report = BUILD/'reports/gradle.log'; report.parent.mkdir(parents=True,exist_ok=True)
    try:
        output = run(command,env=env)
    except PolicyError as error:
        report.write_text(str(error),encoding='utf-8'); raise
    report.write_text(output,encoding='utf-8')
    mpps = [p for p in (ROOT/'patches/build/libs').glob('*.mpp') if 'sources' not in p.name and 'javadoc' not in p.name]
    require(len(mpps)==1, 'Gradle did not produce exactly one patch bundle')
    return mpps[0]


def unit_tests(java_home=None):
    reports = BUILD/'reports'; reports.mkdir(parents=True,exist_ok=True)
    output = run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_personal_*.py','-v'])
    (reports/'python-tests.log').write_text(output,encoding='utf-8'); print(output[-1500:])
    classes = BUILD/'policy-classes'; classes.mkdir(parents=True,exist_ok=True)
    run([java_tool('javac',java_home),'--release','17','-d',classes,
         ROOT/'extensions/extension/src/main/java/com/feurstagram/extension/personal/UpdatePolicy.java',
         ROOT/'tests/PersonalUpdatePolicyTest.java'])
    output = run([java_tool('java',java_home),'-cp',classes,'PersonalUpdatePolicyTest'])
    (reports/'java-policy-tests.log').write_text(output,encoding='utf-8'); print(output.strip())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--unit-only',action='store_true')
    parser.add_argument('--gradle',action='store_true')
    parser.add_argument('--bundle',type=Path,help='Inspect an explicitly supplied compiled bundle without claiming Gradle success')
    parser.add_argument('--cli',type=Path)
    parser.add_argument('--java-home',type=Path)
    args=parser.parse_args(); check_personal_sources(ROOT)
    if args.unit_only: unit_tests(args.java_home)
    if args.gradle or args.bundle:
        require(args.cli is not None, '--cli is required for real compiled patch inspection')
        mpp=build_gradle(args.java_home) if args.gradle else args.bundle
        inspect_bundle(mpp,args.cli,BUILD/'patch-inventory.json',args.java_home)
        output=run([java_tool('java',args.java_home),'-cp',os.pathsep.join([str(mpp.resolve()),str(check_cli(args.cli))]),
                    ROOT/'tests/ReelsScrollingPatchTest.java'])
        report=BUILD/'reports/reels-tests.log'; report.parent.mkdir(parents=True,exist_ok=True)
        report.write_text(output,encoding='utf-8'); print(output.strip())
        output=run([java_tool('java',args.java_home),'-cp',os.pathsep.join([str(mpp.resolve()),str(check_cli(args.cli))]),
                    ROOT/'tests/PersonalBuildIdentityTest.java'])
        (BUILD/'reports/identity-tests.log').write_text(output,encoding='utf-8'); print(output.strip())
    require(args.unit_only or args.gradle or args.bundle, 'Choose a verification mode')


if __name__=='__main__':
    try: main()
    except PolicyError as error:
        print(f'Source validation stopped: {error}',file=sys.stderr); sys.exit(1)
