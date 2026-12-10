from __future__ import annotations
import pytest
from pySim import sysmocom_sja2 as sysmo
from netlabs_sim_studio.api import Capability as C,NotAllowed
from netlabs_sim_studio.plans.auth import plan_auth

S = 'MF/DF.SYSTEM/'
U = 'MF/ADF.USIM/'
K = '465b5ce8b199b49faa5f0a2ee238a6bc'
OPC = 'cd63cb71954a9f4e48a5994e37a02baf'


@pytest.mark.parametrize('use_opc',[True,False])
def test_milenage_programming(snapshot_factory,use_opc):
    snap = snapshot_factory()
    kwargs = {'opc':OPC} if use_opc else {'op':OPC}
    plan = plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,**kwargs)
    assert len(plan.changes) == 3
    for change,cls in zip(plan.changes,[sysmo.EF_USIM_AUTH_KEY,sysmo.EF_USIM_AUTH_KEY_2G,sysmo.EF_SIM_AUTH_KEY], strict=False):
        decoded = cls().decode_hex(change.new_raw)
        assert decoded['key'].hex() == K
        assert decoded['op_opc'].hex() == OPC
        assert decoded['cfg']['use_opc_instead_of_op'] == use_opc
        assert change.secret and change.old_text == '<secret>' and change.new_text == '<secret>'
        assert change.old_raw == snap.files[change.path].raw
        assert change.requires == C.WRITE_AUTH_KEYS
        snap.files[change.path].raw = change.new_raw
    assert not plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,**kwargs)


def test_actual_pysim_paths(snapshot_factory):
    snap = snapshot_factory()
    value = snap.files.pop(S+'EF.USIM_AUTH_KEY')
    value.path = U+'EF.USIM_AUTH_KEY'
    snap.files[value.path] = value
    plan = plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,opc=OPC,res_len=4)
    change = next(c for c in plan.changes if c.path == value.path)
    assert sysmo.EF_USIM_AUTH_KEY().decode_hex(change.new_raw)['cfg']['only_4bytes_res_in_3g']


def test_unknown_old_secret(snapshot_factory):
    snap = snapshot_factory()
    snap.files[S+'EF.USIM_AUTH_KEY'].raw = None
    plan = plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,opc=OPC)
    assert plan.changes[0].old_raw is None
    assert plan.changes[0].old_text == '<secret>'


def test_custom_and_sqn(snapshot_factory):
    snap = snapshot_factory()
    plan = plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,opc=OPC,milenage_constants={'r1':63,'c2':'aa'*16},sqn_config={'flag1':{'sqn_check':False}})
    change = next(c for c in plan.changes if c.path.endswith('EF.MILENAGE_CFG'))
    decoded = sysmo.EF_MILENAGE_CFG().decode_hex(change.new_raw)
    assert decoded['r1'] == 63 and decoded['r2'] == 0 and decoded['c2'].hex() == 'aa'*16
    assert change.requires == C.WRITE_MILENAGE_CONSTANTS and change.secret
    sqn = next(c for c in plan.changes if c.path.endswith('EF.USIM_SQN'))
    assert sqn.requires == C.WRITE_SQN_CONFIG and sqn.secret
    assert not sysmo.EF_USIM_SQN().decode_hex(sqn.new_raw)['flag1']['sqn_check']
    assert any('replay protection' in w for w in plan.warnings)
    with pytest.raises(ValueError): plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,opc=OPC,sqn_config={'flag1':{'ind_len':2}})


@pytest.mark.parametrize('algorithm',['xor','comp128v1','comp128v2','comp128v3'])
def test_2g_algorithms(snapshot_factory,algorithm):
    snap = snapshot_factory()
    plan = plan_auth(snap,'sysmo-sja2',algorithm=algorithm,k=K)
    assert len(plan.changes) == 2
    assert all(c.secret for c in plan.changes)
    assert plan.warnings


def test_tuak_programming(snapshot_factory):
    snap = snapshot_factory('sysmo-sja5',True)
    plan = plan_auth(snap,'sysmo-sja5',algorithm='tuak',k='11'*32,opc='22'*32,res_len=16,tuak_params={'num_of_keccak_iterations':2})
    assert len(plan.changes) == 1
    change = plan.changes[0]
    assert change.requires == C.TUAK and change.secret
    decoded = sysmo.EF_USIM_AUTH_KEY().decode_hex(change.new_raw)
    assert decoded['cfg']['key_length'] == 256
    assert decoded['tuak_cfg']['res_size'] == 128
    assert decoded['num_of_keccak_iterations'] == 2
    assert len(change.new_raw) == 134
    with pytest.raises(NotAllowed): plan_auth(snapshot_factory(),'sysmo-sja2',algorithm='tuak',k=K,opc='11'*32)


@pytest.mark.parametrize('profile',['generic','eastcompeace'])
def test_other_profiles_denied(snapshot_factory,profile):
    with pytest.raises(NotAllowed): plan_auth(snapshot_factory(profile),profile,algorithm='milenage',k=K,opc=OPC)


@pytest.mark.parametrize('kwargs',[{'k':'bad'},{'opc':None},{'op':OPC},{'res_len':7},{'milenage_constants':{'r1':128}},{'sqn_config':{'delta_max':-1}}])
def test_reject_bad_settings(snapshot_factory,kwargs):
    values = {'algorithm':'milenage','k':K,'opc':OPC}
    values.update(kwargs)
    with pytest.raises(ValueError): plan_auth(snapshot_factory(),'sysmo-sja2',**values)


def test_auth_plan_does_not_modify_snapshot(snapshot_factory):
    from copy import deepcopy
    snap = snapshot_factory()
    saved = deepcopy(snap)
    plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,opc=OPC,milenage_constants={'r5':64},sqn_config={'flag1':{'sqn_check':False}})
    assert snap == saved


def test_auth_rejects_wrong_profile_and_sha1(snapshot_factory):
    with pytest.raises(NotAllowed): plan_auth(snapshot_factory(),'sysmo-sja5',algorithm='milenage',k=K,opc=OPC)
    with pytest.raises(NotAllowed): plan_auth(snapshot_factory(),'sysmo-sja2',algorithm='sha1_aka',k=K,opc=OPC)
    snap = snapshot_factory()
    snap.files.pop(S+'EF.USIM_AUTH_KEY')
    with pytest.raises(NotAllowed): plan_auth(snap,'sysmo-sja2',algorithm='milenage',k=K,opc=OPC)


def test_tuak_128_bit_key_and_op_flag(snapshot_factory):
    snap = snapshot_factory('sysmo-sja5',True)
    plan = plan_auth(snap,'sysmo-sja5',algorithm='tuak',k='ab'*16,op='55'*32,res_len=4)
    decoded = sysmo.EF_USIM_AUTH_KEY().decode_hex(plan.changes[0].new_raw)
    assert decoded['cfg']['key_length'] == 128
    assert not decoded['cfg']['use_opc_instead_of_op']
    assert decoded['tuak_cfg']['res_size'] == 32
