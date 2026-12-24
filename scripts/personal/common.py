"""Small process/tool boundary: no shell interpolation and no secret command arguments."""
import os
from pathlib import Path
import shutil
import subprocess
from scripts.personal.policy import PolicyError, config, require, sha256

ROOT = Path(__file__).resolve().parents[2]


def run(argv, cwd=None, env=None):
    result = subprocess.run([str(x) for x in argv], cwd=cwd or ROOT, env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', errors='replace')
    if result.returncode:
        raise PolicyError(f'{Path(str(argv[0])).name} exited {result.returncode}:\n{result.stdout[-12000:]}')
    return result.stdout


def java_tool(name='java', java_home=None):
    home = java_home or os.environ.get('JAVA_HOME')
    executable = Path(home)/'bin'/(name + ('.exe' if os.name == 'nt' else '')) if home else None
    if executable and executable.is_file():
        return str(executable)
    found = shutil.which(name)
    require(found is not None, f'{name} missing; configure JDK 21 JAVA_HOME')
    return found


def check_cli(cli):
    c = config()
    require(Path(cli).is_file(), 'Pinned Morphe CLI is missing; run fetch_tools.py')
    require(sha256(cli) == c['cli']['sha256'], 'Morphe CLI SHA256 mismatch')
    return Path(cli).resolve()


def git_head(root=ROOT):
    return run(['git','rev-parse','HEAD'],cwd=root).strip()


def source_dirty(root=ROOT):
    return bool(run(['git','status','--porcelain'],cwd=root).strip())
