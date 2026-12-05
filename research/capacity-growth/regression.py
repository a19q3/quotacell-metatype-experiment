"""Run the unchanged historical workload with candidate artifacts in isolation."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[2]
candidate = Path(os.environ['EXPERIMENT']).resolve()
historical = Path(os.environ['HISTORICAL_ARTIFACTS']).resolve()
manifest = json.loads(Path(os.environ['CANDIDATE_MANIFEST']).read_text())
artifacts = Path(os.environ['CANDIDATE_BINARIES']).resolve()
for name, record in manifest.items():
    raw = (artifacts / name).read_bytes()
    assert len(raw) == record['bytes']
    assert hashlib.sha256(raw).hexdigest() == record['sha256']
    assert '0x' + hashlib.blake2b(raw, digest_size=32, person=b'ckb-default-hash').hexdigest() == record['ckb_data_hash']
old = json.loads((historical / 'contracts-v0.1.1.json').read_text())
cap = historical / 'quotacell-payment-cap'
assert hashlib.sha256(cap.read_bytes()).hexdigest() == old['quotacell-payment-cap']['sha256']
with tempfile.TemporaryDirectory(prefix='capacity-regression-') as tmp:
    runner = Path(tmp)
    shutil.copytree(root / 'tools', runner / 'tools')
    shutil.copytree(root / 'evidence', runner / 'evidence')
    target = runner / 'target/riscv64imac-unknown-none-elf/release'
    target.mkdir(parents=True)
    for name in manifest:
        (target / name).symlink_to(artifacts / name)
    (target / 'quotacell-payment-cap').symlink_to(cap)
    expected = runner / 'evidence/contracts.json'
    data = json.loads(expected.read_text())
    data['quota-adapter']['sha256'] = manifest['quota-adapter']['sha256']
    expected.write_text(json.dumps(data, indent=2) + '\n')
    if sys.argv[1:] == ['--check']:
        assert (runner / 'tools/compare.py').read_bytes() == (root / 'tools/compare.py').read_bytes()
        print('Candidate artifacts and isolated runner verified')
        raise SystemExit(0)
    if sys.argv[1:]:
        raise SystemExit('Usage: regression.py [--check]')
    metatype = Path(os.environ['METATYPE_TOOLS']).resolve().parent
    env = dict(os.environ, PYTHONPATH=str(metatype / 'tools'))
    subprocess.run([sys.executable, str(runner / 'tools/compare.py'), '--ckb', os.environ['CKB'],
                    '--metatype', str(metatype), '--dispatcher', str(historical / 'metatype'),
                    '--baseline', os.environ['BASELINE']], cwd=runner, env=env, check=True)
