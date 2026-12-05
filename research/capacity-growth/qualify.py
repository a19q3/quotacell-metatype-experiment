"""Qualify candidate owner-only capacity growth on isolated CKB devnet."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

out = Path(os.environ['OUT'])
sys.path[:0] = [str(Path(os.environ['EXPERIMENT']) / 'tools'), os.environ['METATYPE_TOOLS']]
import compare
from compare import LEGACY_DISPATCHER_SHA
from devnet import Devnet, RpcError, CKB, binary, ckb_hash, hx, point, raw_transaction, sign, output

spec = importlib.util.spec_from_file_location('boundaries', str(Path(__file__).with_name('boundary.py')))
boundaries = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boundaries)
Pocket = boundaries.BoundaryPocket
compare.QUOTA_LIMIT = 244 * CKB
CKB_BIN = os.environ['CKB']

def capture(p, name, operation, actor=0, **kwargs):
    p.capture_only = True
    try:
        p.transition(name, operation, actor, **kwargs)
        return copy.deepcopy(p.last_tx)
    finally:
        p.capture_only = False

def growth_transaction(p, shared, delta):
    return p.attachment(shared, delta)

def rpc(node, method, *params):
    try:
        return {'result': node.call(method, *params)}
    except RpcError as exc:
        return {'error': exc.args[0]}

def rejection(node, tx):
    result = {'tx_hash':hx(ckb_hash(raw_transaction(tx))), 'signed_transaction':tx,
              'dry_run':rpc(node,'dry_run_transaction',tx),
              'send_transaction':rpc(node,'send_transaction',tx,'passthrough')}
    assert 'error' in result['send_transaction'], result
    error = result['send_transaction']['error']
    assert error['code'] == -302 and 'ValidationFailure' in error['message'], error
    assert 'InsufficientCellCapacity' not in error['message'], error
    return result

def snapshot_attach(p, shared, delta):
    before = p.snapshot()
    tx = growth_transaction(p, shared, delta)
    dry = rpc(p.node,'dry_run_transaction',tx)
    assert 'result' in dry, dry
    txid = p.node.commit(tx)
    p.policy, p.actors[0] = point(txid,0), point(txid,1)
    p.actor_capacity[0] = int(tx['outputs'][1]['capacity'],16)
    p.active_capacity = int(tx['outputs'][0]['capacity'],16)
    p.cap_attached, p.policy_shared = True, shared
    after = p.snapshot()
    for k in ('physical_type_hash','fund_lock_hash','pocket_namespace','adapter_table_hash',
              'quota_state_hash','shared_used_ckb','individual_used_ckb','enabled_mask'):
        assert before[k] == after[k],k
    assert p.active_capacity == (582 if not shared else 496)*CKB
    return {'before':before,'after':after,'dry_run':dry,'committed_tx_hash':txid,'signed_transaction':tx}

def mutate_payment(p, delta):
    tx = capture(p, 'delegate_mutation', 'pay', 1, amount=61)
    # Transfer the capacity delta between policy and actor change, preserving fees and all fund outputs.
    tx['outputs'][0]['capacity'] = hex(int(tx['outputs'][0]['capacity'],16)+delta*CKB)
    tx['outputs'][-1]['capacity'] = hex(int(tx['outputs'][-1]['capacity'],16)-delta*CKB)
    return sign(tx,p.keys[1],[1])

def owner_decrease(p):
    tx = capture(p,'owner_decrease','attach',attach=True)
    tx['outputs'][0]['capacity'] = hex(int(tx['outputs'][0]['capacity'],16)-CKB)
    tx['outputs'][1]['capacity'] = hex(int(tx['outputs'][1]['capacity'],16)+CKB)
    return sign(tx,p.keys[0],[1])

def owner_topup_protected(p):
    tx = growth_transaction(p,False,1)
    fund,value = p.funds[0]
    tx['inputs'].append({'previous_output':fund,'since':'0x0'})
    tx['witnesses'].append('0x')
    tx['outputs'].append(output(value,p.fund_lock))
    tx['outputs_data'].append('0x')
    return sign(tx,p.keys[0],[1])

def main():
    artifacts=Path(os.environ['CANDIDATE_BINARIES'])
    manifest=json.loads(Path(os.environ['CANDIDATE_MANIFEST']).read_text())
    code={}
    for n in ('composed-fund-lock','quota-adapter'):
        raw=(artifacts/n).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==manifest[n]['sha256']
        assert hx(ckb_hash(raw))==manifest[n]['ckb_data_hash']
        code[n]=raw
    previous=Path(os.environ['HISTORICAL_ARTIFACTS'])
    code['metatype']=(previous/'metatype').read_bytes()
    assert hashlib.sha256(code['metatype']).hexdigest()==LEGACY_DISPATCHER_SHA
    code['quotacell-payment-cap']=(previous/'quotacell-payment-cap').read_bytes()
    old=json.loads((previous/'contracts-v0.1.1.json').read_text())
    assert hashlib.sha256(code['quotacell-payment-cap']).hexdigest()==old['quotacell-payment-cap']['sha256']
    result={'code_hashes':{n:{'sha256':hashlib.sha256(v).hexdigest(),'ckb_data_hash':hx(ckb_hash(v))} for n,v in code.items()},'cases':{}}
    cases=result['cases']
    with Devnet(CKB_BIN) as node:
        print('Testing inline growth and payments',file=sys.stderr,flush=True)
        p=boundaries.create(node,code,517,False)
        pre=capture(p,'pre_cap_62','pay',1,amount=62)
        cases['pre_cap_62']={'signed_transaction':pre,'dry_run':rpc(node,'dry_run_transaction',pre)}
        assert 'result' in cases['pre_cap_62']['dry_run']
        cases['inline_517_to_582']=snapshot_attach(p,False,65)
        tx=capture(p,'post_cap_62','pay',1,amount=62)
        cases['post_cap_62_rejected']=rejection(node,tx)
        assert p.payments==[61*CKB,0]
        p.transition('positive_61','pay',1,amount=61)
        cases['positive_61']={'result':p.results['positive_61'],'signed_transaction':p.last_tx,'snapshot':p.snapshot()}
        assert p.payments==[122*CKB,0]
        print('Testing closure and recovery',file=sys.stderr,flush=True)
        p.transition('close','close')
        cases['closure']={'result':p.results['close'],'signed_transaction':p.last_tx}
        assert p.closed
        p.fund('late_deposit',[105])
        cases['late_deposit']=p.results['late_deposit']
        p.recover_independently('late_owner_recovery',0)
        cases['late_owner_recovery']={'result':p.results['late_owner_recovery'],'signed_transaction':p.last_tx}
        assert not p.funds
        (out/'qualification-results.json').write_text(json.dumps(result,indent=2)+'\n')
        print('Testing shared growth',file=sys.stderr,flush=True)
        q=boundaries.create(node,code,494,True)
        cases['shared_494_to_496']=snapshot_attach(q,True,2)
        print('Testing unauthorized capacity and state changes',file=sys.stderr,flush=True)
        guard=boundaries.create(node,code,600,False)
        cases['delegate_capacity_increase']=rejection(node,mutate_payment(guard,1))
        cases['delegate_capacity_decrease']=rejection(node,mutate_payment(guard,-1))
        cases['owner_capacity_decrease']=rejection(node,owner_decrease(guard))
        cases['owner_topup_protected_input']=rejection(node,owner_topup_protected(guard))
        cases['attachment_with_quota_change']=rejection(node,capture(guard,'unauthorized_state_change','revoke',attach=True))
    (out/'qualification-results.json').write_text(json.dumps(result,indent=2)+'\n')

if __name__=='__main__':
    main()
