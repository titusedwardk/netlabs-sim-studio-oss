import pytest
from netlabs_sim_studio import codecs as c
from netlabs_sim_studio.api import PlmnEntry


@pytest.mark.parametrize('imsi,raw', [('001010000000102','080910100000001020'),('262011106487504','082926101160845740'),('00101000000017','0801101000000010f7')])
def test_imsi(imsi, raw):
    assert c.encode_imsi(imsi) == raw
    assert c.decode_imsi(raw) == imsi


@pytest.mark.parametrize('mcc,mnc,raw', [('001','01','00f110'),('001','001','001100'),('310','260','130062')])
def test_plmn(mcc,mnc,raw):
    assert c.encode_plmn(mcc,mnc) == raw
    assert c.decode_plmn(raw) == (mcc,mnc)


def test_act():
    entry = PlmnEntry('001','01', frozenset({'utran','eutran','ngran','gsm','gsm-compact'}))
    assert c.encode_plmn_act(entry) == '00f110c8c0'
    assert c.decode_plmn_act('00f110c8c0') == entry
    for name in ('utran','eutran','ngran','gsm','gsm-compact','eutran-wb-s1','eutran-nb-s1','ec-gsm-iot'):
        e = PlmnEntry('310','260',frozenset({name}))
        assert c.decode_plmn_act(c.encode_plmn_act(e)) == e
    assert c.decode_plmn('ffffff') is None
    assert c.decode_plmn_act('ffffff0000') is None


@pytest.mark.parametrize('name', ['netLabs!UG-5G','GSM-R CH','日本','€^'])
def test_spn(name):
    raw = c.encode_spn(name,1)
    assert len(raw) == 34
    assert c.decode_spn(raw)['spn'] == name
    assert c.decode_spn(raw)['display_cond'] == 1
    if name == 'GSM-R CH':
        assert raw == '0147534d2d52204348ffffffffffffffff'


def test_ad_acc():
    assert c.encode_ad(3,'010001a2ffff') == '010001a3ffff'
    assert c.decode_ad('01000103') == 3
    assert c.decode_ad('000000') is None
    assert c.encode_acc({0,1,3,5,15}) == '802b'
    assert c.encode_acc(0x802b) == '802b'
    assert c.decode_acc('802b') == {0,1,3,5,15}


@pytest.mark.parametrize('kind,size,expected', [
    ('loci',11,'ffffffff00f110fffeff01'),
    ('psloci',14,'ffffffffffffff00f110fffeff01'),
    ('eps',18,'0bf6ffffffffffffffffffff00f110fffe01'),
    ('5gs',20,'ffffffffffffffffffffffffff00f110fffffe01')])
def test_location(kind,size,expected):
    assert c.encode_loci_reset(kind,'001','01',size) == expected
    with pytest.raises(ValueError): c.encode_loci_reset(kind,'001','01',size+1)


def test_msisdn():
    raw = c.encode_msisdn('+4917279119183','Eigene Rufnummer')
    assert raw == '456967656e65205275666e756d6d6572ffffffff0891947172199181f3ffffffffff'
    assert c.decode_msisdn(raw)['number'] == '+4917279119183'
    assert c.decode_msisdn(raw)['alpha_id'] == 'Eigene Rufnummer'
    assert c.decode_msisdn('ff'*34)['number'] == ''


def test_service_tables():
    assert c.service_names('UST')[124] == 'Subscription identifier privacy support'
    assert len(c.service_names('IST')) >= 22
    assert len(c.service_names('EST')) == 3
    assert c.service_table_set('00'*12,{1,96},set()) == '01'+'00'*10+'80'
    assert c.service_table_set('ff'*12,set(),{1,96}) == 'fe'+'ff'*10+'7f'
    with pytest.raises(ValueError,match='12-byte'): c.service_table_set('00'*12,{124},set())
    with pytest.raises(ValueError): c.service_table_set('00',{1},{1})


@pytest.mark.parametrize('kind,value,raw', [
    ('impi','a@b','8003614062'),('impu','sip:a@b','80077369703a614062'),
    ('domain','ims.example','800b696d732e6578616d706c65'),
    ('pcscf','192.168.12.34','800501c0a80c22'),
    ('pcscf','fe80::42:d7ff:fe53:335','801102fe800000000000000042d7fffe530335'),
    ('pcscf','ims.example','800c00696d732e6578616d706c65')])
def test_isim(kind,value,raw):
    assert c.encode_isim(kind,value) == raw
    assert c.decode_isim(kind,raw+'ffff') == value
    assert getattr(c,'decode_'+kind)(getattr(c,'encode_'+kind)(value,40)) == value


def test_suci():
    schemes = [{'priority':0,'identifier':1,'key_index':1},{'priority':1,'identifier':0,'key_index':0}]
    key = '4e858c4d49d1343e6181284c47ca721730c98742cb7c6182d2e8126e08088d36'
    keys = [{'hnet_pubkey_identifier':10,'hnet_pubkey':key}]
    raw = c.encode_suci_calc_info(schemes,keys)
    assert raw == 'a00401010000a12580010a8120'+key
    assert c.decode_suci_calc_info(raw+'ff'*10) == {'prot_scheme_id_list':schemes,'hnet_pubkey_list':keys}
    assert c.encode_routing_indicator('123') == '21f3ffff'
    assert c.decode_routing_indicator('21f3ffff') == '123'


@pytest.mark.parametrize('fn,args', [(c.encode_imsi,('abc',)),(c.encode_plmn,('001','1')),(c.encode_acc,(65536,)),(c.encode_ad,(4,)),(c.encode_spn,('x'*17,)),(c.encode_msisdn,('1'*21,)),(c.encode_routing_indicator,('12345',))])
def test_validation(fn,args):
    with pytest.raises(ValueError): fn(*args)


def test_spn_variable_length_and_unicode_bytes():
    assert c.encode_spn('日本',0) == '008065e5672c'+'ff'*11
    raw = c.encode_spn('short',2,24)
    assert len(raw) == 48 and c.decode_spn(raw)['spn'] == 'short'
    with pytest.raises(ValueError,match='SPN'): c.encode_spn('too long',0,4)


def test_imsi_rejects_wrong_identity_type():
    with pytest.raises(ValueError): c.decode_imsi('080010100000001020')
    with pytest.raises(ValueError): c.decode_imsi('ff'*9)
    with pytest.raises(ValueError): c.decode_plmn('00e110')


def test_loci_pysim_roundtrips():
    from pySim import ts_31_102 as t
    for kind,cls,size in [('loci',t.EF_LOCI,11),('psloci',t.EF_PSLOCI,14),('eps',t.EF_EPSLOCI,18),('5gs',t.EF_5GS3GPPLOCI,20)]:
        raw = c.encode_loci_reset(kind,'310','260',size)
        ef = cls()
        assert ef.encode_hex(ef.decode_hex(raw)).lower() == raw


def test_ad_unknown_nibble_preserved_rfu():
    assert c.decode_ad('000000ff') is None
    assert c.encode_ad(2,'000000ff') == '000000f2'


def test_suci_profile_b_codec():
    public = '0272da71976234ce833a6907425867b82e074d44ef907dfb4b3e21c1c2256ebcd1'
    schemes = [{'priority':0,'identifier':2,'key_index':1}]
    keys = [{'hnet_pubkey_identifier':23,'hnet_pubkey':public}]
    raw = c.encode_suci_calc_info(schemes,keys)
    assert raw == 'a0020201a1268001178121'+public
    assert c.decode_suci_calc_info(raw) == {'prot_scheme_id_list':schemes,'hnet_pubkey_list':keys}
    with pytest.raises(ValueError): c.encode_suci_calc_info([{'identifier':1,'key_index':1}],keys)
    with pytest.raises(ValueError): c.encode_suci_calc_info([{'identifier':2,'key_index':0}],keys)
    with pytest.raises(ValueError): c.encode_suci_calc_info(schemes,keys+keys)
