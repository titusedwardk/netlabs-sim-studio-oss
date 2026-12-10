from __future__ import annotations
import pytest
from netlabs_sim_studio.api import Capability as C,NotAllowed,PlmnEntry
from netlabs_sim_studio import codecs as c
from netlabs_sim_studio import plans as p

U = 'MF/ADF.USIM/'
I = 'MF/ADF.ISIM/'
F = U+'DF.5GS/'


def apply_to_snapshot(snap,plan):
    for change in plan.changes:
        value = snap.files[change.path]
        if change.record:
            value.records[change.record-1] = change.new_raw
        else:
            value.raw = change.new_raw


def assert_complete(snap,plan):
    pairs = [(x.path,x.record) for x in plan.changes]
    assert len(set(pairs)) == len(pairs)
    for change in plan.changes:
        value = snap.files[change.path]
        old = value.records[change.record-1] if change.record else value.raw
        assert change.old_raw == old
        assert change.old_text and change.new_text and change.description
        assert change.new_raw != change.old_raw
        assert change.requires is not None


def test_preset_byte_for_byte_reference_script(snapshot_factory):
    snap = snapshot_factory(fiveg=True)
    imsi = '001010000000102'
    plan = p.plan_test_plmn(snap,mcc='001',mnc='01',imsi=imsi,spn='netLabs!UG-5G')
    by_path = {x.path:x for x in plan.changes}
    # Literal outputs of program-test-plmn.py, with partial update writes expanded
    # to full files by preserving the trailing bytes from this fixture.
    expected = {
        U+'EF.IMSI':'080910100000001020',
        U+'EF.HPLMNwAcT':'00f110c8c0'+'130062c8c0',
        U+'EF.OPLMNwAcT':'00f110c8c0'+'ff'*5,
        U+'EF.PLMNwAcT':'00f110c8c0'+'ff'*5,
        U+'EF.LOCI':'ffffffff00f110fffeff01',
        U+'EF.PSLOCI':'ffffffffffffff00f110fffeff01',
        U+'EF.EPSLOCI':'0bf6ffffffffffffffffffff00f110fffe01',
        U+'EF.SPN':'006e65744c6162732155472d3547ffffff',
        F+'EF.5GS3GPPLOCI':'ffffffffffffffffffffffffff00f110fffffe01'}
    assert {path:change.new_raw for path,change in by_path.items()} == expected
    assert any('FPLMN' in x for x in plan.warnings)
    assert not any('reject state' in x for x in plan.warnings)
    assert_complete(snap,plan)
    apply_to_snapshot(snap,plan)
    assert not p.plan_test_plmn(snap,mcc='001',mnc='01',imsi=imsi,spn='netLabs!UG-5G')


def test_identity_and_noops(snapshot_factory):
    snap = snapshot_factory()
    plan = p.plan_identity(snap,imsi='001010000000102',msisdn='+256700000001',spn='NEW',acc={0,15},mnc_length=3,iccid='8988211000000000001')
    assert_complete(snap,plan)
    assert {x.requires for x in plan.changes} == {C.WRITE_IMSI,C.WRITE_MSISDN,C.WRITE_SPN,C.WRITE_ACC,C.WRITE_AD,C.WRITE_ICCID}
    assert any('HPLMN' in x for x in plan.warnings)
    assert any('reject state' in x for x in plan.warnings)
    msisdn = next(x for x in plan.changes if x.requires == C.WRITE_MSISDN)
    assert c.decode_msisdn(msisdn.new_raw)['alpha_id'] == 'My line'
    assert msisdn.record == 1
    apply_to_snapshot(snap,plan)
    assert not p.plan_identity(snap,imsi='001010000000102',msisdn='+256700000001',spn='NEW',acc={0,15},mnc_length=3,iccid='8988211000000000001')


def test_mnc_length_correction(snapshot_factory):
    snap = snapshot_factory()
    plan = p.plan_test_plmn(snap,mcc='001',mnc='001')
    assert next(x.new_raw for x in plan.changes if x.path == U+'EF.AD') == '00000003'
    assert any('EF.AD disagrees' in x for x in plan.warnings)


def test_plmn_lists_and_bounds(snapshot_factory):
    snap = snapshot_factory()
    entry = PlmnEntry('001','001')
    plan = p.plan_plmn_lists(snap,hplmn=[entry],oplmn=[],plmn=[entry],ehplmn=[('001','01')],clear_fplmn=True)
    assert_complete(snap,plan)
    assert next(x.new_raw for x in plan.changes if x.path == U+'EF.HPLMNwAcT') == c.encode_plmn_act(entry)+'ff'*5
    assert next(x.new_raw for x in plan.changes if x.path == U+'EF.FPLMN') == 'ff'*12
    apply_to_snapshot(snap,plan)
    assert not p.plan_plmn_lists(snap,hplmn=[entry],oplmn=[],plmn=[entry],ehplmn=[('001','01')],clear_fplmn=True)
    with pytest.raises(ValueError): p.plan_plmn_lists(snap,hplmn=[entry]*3)
    del snap.files[U+'EF.EHPLMN']
    with pytest.raises(NotAllowed): p.plan_plmn_lists(snap,ehplmn=[])


def test_services(snapshot_factory):
    snap = snapshot_factory()
    with pytest.raises(ValueError,match='12-byte'): p.plan_services(snap,'UST',{124},set())
    snap.files[U+'EF.UST'].raw = '00'*16
    plan = p.plan_services(snap,'UST',{122,124,125},set())
    assert any('DF.5GS' in w for w in plan.warnings)
    assert any('SUCI_Calc_Info' in w for w in plan.warnings)
    assert_complete(snap,plan)
    apply_to_snapshot(snap,plan)
    assert not p.plan_services(snap,'UST',{122,124,125},set())
    assert p.plan_services(snap,'IST',{1},set()).changes[0].path == I+'EF.IST'
    assert p.plan_services(snap,'EST',{3},set()).changes[0].path == U+'EF.EST'


def test_isim_records_clear_unused(snapshot_factory):
    snap = snapshot_factory()
    plan = p.plan_isim(snap,impi='new@ims.example',domain='new.example',impus=['sip:new@ims.example','tel:+123'],pcscf=['2001:db8::1','pcscf.example'])
    assert_complete(snap,plan)
    apply_to_snapshot(snap,plan)
    assert not p.plan_isim(snap,impi='new@ims.example',domain='new.example',impus=['sip:new@ims.example','tel:+123'],pcscf=['2001:db8::1','pcscf.example'])
    clearing = p.plan_isim(snap,impus=[])
    assert all(x.new_raw == 'ff'*64 for x in clearing.changes)
    with pytest.raises(ValueError): p.plan_isim(snap,impus=['x']*3)
    with pytest.raises(ValueError): p.plan_isim(snap,domain='x'*100)


def test_suci(snapshot_factory):
    snap = snapshot_factory('sysmo-sja5',True)
    schemes = [{'identifier':1,'key_index':1}]
    keys = [{'hnet_pubkey_identifier':1,'hnet_pubkey':'11'*32}]
    plan = p.plan_suci(snap,protection_schemes=schemes,hn_keys=keys,routing_indicator='123',suci_by_usim=True)
    assert_complete(snap,plan)
    assert all(not x.secret for x in plan.changes)  # Only public keys go into DF.5GS.
    assert {x.requires for x in plan.changes} == {C.WRITE_SUCI,C.WRITE_SERVICES}
    apply_to_snapshot(snap,plan)
    assert not p.plan_suci(snap,protection_schemes=schemes,hn_keys=keys,routing_indicator='123',suci_by_usim=True)
    with pytest.raises(NotAllowed): p.plan_suci(snapshot_factory(),protection_schemes=schemes,hn_keys=keys)


def test_failed_files_not_created(snapshot_factory):
    snap = snapshot_factory()
    snap.files[U+'EF.SPN'].error = 'not present (6A82)'
    with pytest.raises(NotAllowed): p.plan_identity(snap,spn='test')
    plan = p.plan_reset_loci(snap,mcc='001',mnc='01')
    assert len(plan.changes) == 3
    assert_complete(snap,plan)
    apply_to_snapshot(snap,plan)
    assert not p.plan_reset_loci(snap,mcc='001',mnc='01')


def test_plan_does_not_modify_snapshot(snapshot_factory):
    from copy import deepcopy
    snap = snapshot_factory('sysmo-sja5',True)
    saved = deepcopy(snap)
    p.plan_identity(snap,imsi='001010000000102',spn='日本')
    p.plan_test_plmn(snap,mcc='001',mnc='001')
    p.plan_plmn_lists(snap,hplmn=[PlmnEntry('001','001')],clear_fplmn=True)
    p.plan_services(snap,'UST',{124,125},set())
    p.plan_isim(snap,impus=['sip:new@example'],pcscf=[])
    assert snap == saved


def test_preset_warnings_describe_final_state(snapshot_factory):
    snap = snapshot_factory()
    plan = p.plan_test_plmn(snap,mcc='001',mnc='01',imsi='001010000000102')
    assert not any('differs from HPLMN' in w for w in plan.warnings)
    assert any('FPLMN' in w for w in plan.warnings)
    mismatch = p.plan_test_plmn(snap,mcc='001',mnc='01',imsi='310260000000178')
    assert any('differs from the requested' in w for w in mismatch.warnings)


def test_ust_125_requires_124(snapshot_factory):
    snap = snapshot_factory('sysmo-sja5',True)
    plan = p.plan_services(snap,'UST',{125},set())
    assert any('requires UST 124' in w for w in plan.warnings)


def test_suci_requires_schemes(snapshot_factory):
    with pytest.raises(ValueError): p.plan_suci(snapshot_factory('sysmo-sja5',True),protection_schemes=[],hn_keys=[])


def test_record_padding_and_clear_warnings(snapshot_factory):
    snap = snapshot_factory()
    snap.files[U+'EF.MSISDN'].records[0] = 'ff'*34
    plan = p.plan_identity(snap,msisdn='+123')
    assert c.decode_msisdn(plan.changes[0].new_raw)['number'] == '+123'
    plan = p.plan_plmn_lists(snap,hplmn=[PlmnEntry('001','01')],clear_fplmn=True)
    assert not any('FPLMN contains' in w for w in plan.warnings)


def test_unreadable_reject_state_is_not_hidden(snapshot_factory):
    snap = snapshot_factory()
    snap.files[U+'EF.LOCI'].error = 'read access denied'
    plan = p.plan_test_plmn(snap,mcc='001',mnc='01')
    assert any('EF.LOCI still contains' in w for w in plan.warnings)
    assert any('IMSI MCC/MNC differs' in w for w in plan.warnings)
