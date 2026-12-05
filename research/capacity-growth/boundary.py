"""Profile E attachment capacity boundaries on a disposable CKB devnet."""
import copy
import hashlib
import json
import os
import sys
from pathlib import Path

out = Path(os.environ['OUT'])
sys.path[:0] = [str(Path(os.environ['EXPERIMENT']) / 'tools'), os.environ['METATYPE_TOOLS']]
from compare import Pocket, LEGACY_DISPATCHER_SHA
from devnet import Devnet, RpcError, CKB, FEE, binary, ckb_hash, hx, occupied, output, point, raw_transaction, sign, transaction

CKB_BIN = os.environ['CKB']

class BoundaryPocket(Pocket):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.capture_only = False
        self.last_tx = None
    def record(self, name, tx, failure=None, verify_only=False):
        self.last_tx = copy.deepcopy(tx)
        if self.capture_only:
            return None
        return super().record(name, tx, failure, verify_only)
    def create_shared(self):
        data = self.data(self.state(), shared=True, attached=False)
        balance = self.actor_capacity[0] - self.active_capacity - FEE
        tx = transaction([self.actors[0]],
                         [output(self.active_capacity, self.policy_lock, self.ty), output(balance, self.owner)],
                         [data, b''], self.dependencies(shared_output=True, attached_output=False), self.headers)
        self.policy_shared = True
        txid = self.record('create_shared', sign(tx, self.keys[0], [0]))
        self.policy, self.actors[0] = point(txid, 0), point(txid, 1)
        self.actor_capacity[0] = balance
    def attachment(self, shared, added_ckb=0):
        self.capture_only = True
        self.transition('captured_attachment', 'attach', attach=True, shared_out=shared)
        self.capture_only = False
        tx = copy.deepcopy(self.last_tx)
        if added_ckb:
            delta = added_ckb * CKB
            tx['outputs'][0]['capacity'] = hex(int(tx['outputs'][0]['capacity'], 16) + delta)
            tx['outputs'][1]['capacity'] = hex(int(tx['outputs'][1]['capacity'], 16) - delta)
            sign(tx, self.keys[0], [1])
        return tx

def call(node, method, *args):
    try:
        return {'result': node.call(method, *args)}
    except RpcError as e:
        return {'error': e.args[0]}

def attempt(node, pocket, name, shared, increase):
    tx = pocket.attachment(shared, increase)
    cell = tx['outputs'][0]
    data = binary(tx['outputs_data'][0])
    record = {'signed_transaction': tx, 'tx_hash': hx(ckb_hash(raw_transaction(tx))),
              'input_capacity_ckb': pocket.active_capacity // CKB,
              'successor_capacity_ckb': int(cell['capacity'],16) // CKB,
              'successor_occupied_ckb': occupied(cell['lock'],cell['type'],data) // CKB,
              'dry_run': call(node, 'dry_run_transaction', tx),
              'send_transaction': call(node, 'send_transaction', tx, 'passthrough')}
    if 'result' in record['send_transaction']:
        raise RuntimeError('An anticipated negative case was accepted: ' + name)
    return record

def create(node, code, capacity, shared):
    p = BoundaryPocket(node, 'E', code)
    p.active_capacity = capacity * CKB
    if shared:
        p.create_shared()
    else:
        p.create()
    p.fund('deposit', [256])
    p.transition('delegate_1', 'pay', 1, shared_out=shared)
    snap = p.snapshot()
    assert snap['occupied_ckb'] == (494 if shared else 517)
    assert snap['shared_used_ckb'] == 61 and snap['individual_used_ckb'] == [61,0]
    return p

def commit_attachment(p, shared):
    before = p.snapshot()
    p.transition('attach', 'attach', attach=True, shared_out=shared)
    after = p.snapshot()
    for k in ('physical_type_hash','fund_lock_hash','pocket_namespace','adapter_table_hash',
              'quota_state_hash','shared_used_ckb','individual_used_ckb','enabled_mask'):
        assert before[k] == after[k], k
    assert before['policy_outpoint'] != after['policy_outpoint']
    assert after['attached_constraints'] == ['quota','cap']
    return {'before': before, 'after': after, 'result': p.results['attach'],
            'signed_transaction': p.last_tx}

def main():
    prev = Path(os.environ['HISTORICAL_ARTIFACTS'])
    artifacts = prev
    manifest = json.loads((prev/'contracts-v0.1.1.json').read_text())
    code = {}
    for name in ('composed-fund-lock','quota-adapter','quotacell-payment-cap'):
        raw = (artifacts/name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == manifest[name]['sha256']
        assert hx(ckb_hash(raw)) == manifest[name]['ckb_data_hash']
        code[name] = raw
    code['metatype'] = (prev/'metatype').read_bytes()
    assert hashlib.sha256(code['metatype']).hexdigest() == LEGACY_DISPATCHER_SHA
    result = {'contract_sha256': {k:hashlib.sha256(v).hexdigest() for k,v in code.items()}, 'cases': {}}
    with Devnet(CKB_BIN) as node:
        p = create(node, code, 517, False)
        result['cases']['inline_517_initial_snapshot'] = p.snapshot()
        result['cases']['inline_517_to_inline_517'] = attempt(node,p,'inline_517',False,0)
        result['cases']['inline_517_to_inline_582'] = attempt(node,p,'inline_582',False,65)
        result['cases']['inline_517_to_shared_517'] = commit_attachment(p,True)
        (out/'results.json').write_text(json.dumps(result,indent=2)+'\n')
        q = create(node, code, 494, True)
        result['cases']['shared_494_initial_snapshot'] = q.snapshot()
        result['cases']['shared_494_to_shared_494'] = attempt(node,q,'shared_494',True,0)
        result['cases']['shared_494_to_shared_496'] = attempt(node,q,'shared_496',True,2)
        (out/'results.json').write_text(json.dumps(result,indent=2)+'\n')
        control = create(node, code, 600, False)
        result['cases']['positive_600_inline'] = commit_attachment(control,False)
    (out/'results.json').write_text(json.dumps(result,indent=2)+'\n')

if __name__ == '__main__':
    main()
