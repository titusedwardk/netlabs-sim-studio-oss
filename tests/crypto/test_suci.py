"""TS 33.501 Annex C.4 ECIES Profile A/B official IMSI-based test data.
https://www.etsi.org/deliver/etsi_ts/133500_133599/133501/18.09.00_60/ts_133501v180900p.pdf
"""
import os
import pytest
from cryptography.hazmat.primitives import serialization
from netlabs_sim_studio.crypto import suci as s

VECTORS = [
('A','c53c22208b61860b06c62e5406a7b330c2b577aa5558981510d128247d38bd1d',
 '5a8d38864820197c3394b92613b20b91633cbd897119273bf8e4a6f4eec0a650',
 'c80949f13ebe61af4ebdbd293ea4f942696b9e815d7e8f0096bbf6ed7de62256',
 'b2e92f836055a255837debf850b528997ce0201cb82adfe4be1f587d07d8457dcb02352410cddd9e730ef3fa87'),
('B','f1ab1074477ebcc7f554ea1c5fc368b1616730155e0041ac447d6301975fecda',
 '0272da71976234ce833a6907425867b82e074d44ef907dfb4b3e21c1c2256ebcd1',
 '99798858a1dc6a2c68637149a4b1dbfd1fdff5addd62a2142f06699ed7602529',
 '039aab8376597021e855679a9778ea0b67396e68c66df32c0f41e9acca2da9b9d146a33fc2716ac7dae96aa30a4d')]


@pytest.mark.parametrize('profile,private,public,eph,expected', VECTORS)
def test_official_suci(profile,private,public,eph,expected):
    assert s.public_key(profile,private) == public
    assert s.conceal(profile,public,bytes.fromhex('00012080f6'),ephemeral_private=eph).hex() == expected
    assert s.deconceal(profile,private,expected).hex() == '00012080f6'
    scheme = '1' if profile == 'A' else '2'
    assert s.deconceal_suci(f'suci-0-274-012-0-{scheme}-1-{expected}', private) == '274012001002086'
    bad = bytes.fromhex(expected[:-2]+'00')
    with pytest.raises(ValueError,match='MAC'): s.deconceal(profile,private,bad)


@pytest.mark.parametrize('profile', ['A','B'])
def test_generated_keys_and_export(profile,tmp_path):
    private,public = s.generate_hn_keypair(profile)
    assert len(private) == 64
    assert len(public) == (64 if profile == 'A' else 66)
    output = s.conceal(profile,public,b'self-test')
    assert s.deconceal(profile,private,output) == b'self-test'
    assert s.conceal(profile,public,b'self-test') != output
    pem = s.export_hnet_key(profile,private)
    key = serialization.load_pem_private_key(pem.encode(),password=None)
    assert key is not None
    target = s.write_hnet_key(tmp_path/'key.pem',profile,private)
    assert target.read_text() == pem
    assert os.stat(target).st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError): s.write_hnet_key(target,profile,private)
    assert target.read_text() == pem


def test_reject_invalid_inputs():
    with pytest.raises(ValueError): s.generate_hn_keypair('C')
    with pytest.raises(ValueError): s.deconceal('A','00'*32,b'')
    with pytest.raises(ValueError): s.public_key('B','00'*32)
    with pytest.raises(ValueError): s.conceal('A','00'*32,b'data')
    with pytest.raises(ValueError): s.deconceal_suci('suci-0-001-01-0-0-0-123','00'*32)
