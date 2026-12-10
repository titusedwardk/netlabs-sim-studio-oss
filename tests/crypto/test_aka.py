import pytest
from netlabs_sim_studio.api import AuthResponse
from netlabs_sim_studio.crypto import aka,keys,milenage,xor3g,tuak

K = '465b5ce8b199b49faa5f0a2ee238a6bc'
OP = 'cdc202d5123e20f62b6d676ac72cb318'
OPC = 'cd63cb71954a9f4e48a5994e37a02baf'
RAND = bytes.fromhex('23553cbe9637a89d218ae64dae47bf35')


def test_vector_and_check():
    vector = aka.generate_vector(K,OPC,int('ff9bb4d0b607',16),'b9b9',RAND)
    assert vector.autn.hex() == '55f328b43577b9b94a9ffac354dfafb3'
    assert vector == aka.generate_vector(K,sqn=int('ff9bb4d0b607',16),amf='b9b9',rand=RAND,op=OP)
    assert 'secret' in repr(vector) and OPC not in repr(vector)
    response = AuthResponse('9000','success',vector.xres.hex(),vector.ck.hex(),vector.ik.hex())
    assert aka.check(vector,response).ok
    response.ck = '00'*16
    outcome = aka.check(vector,response)
    assert not outcome.ok and outcome.kind == 'mismatch' and 'CK' in outcome.details[0]
    assert '00'*16 not in str(outcome)
    response.kind = 'sync_failure'
    assert aka.check(vector,response).kind == 'sync_failure'


@pytest.mark.parametrize('algorithm,k,opc,module,params',[
    ('milenage',K,OPC,milenage,{}),('xor',K,None,xor3g,{}),
    ('tuak','ab'*16,'bd04d9530e87513c5d837ac2ad954623a8e2330c115305a73eb45d1f40cccbff',tuak,{'iterations':2})])
def test_auts_verified(algorithm,k,opc,module,params):
    seq = bytes.fromhex('010203040506')
    ak = module.f5star(k,opc,RAND,**params)
    auts = bytes(x^y for x,y in zip(seq,ak, strict=False))+module.f1star(k,opc,RAND,seq,b'\0\0',**params)
    assert aka.resync_sqn(k,opc,RAND,auts,algorithm,**params) == int.from_bytes(seq,'big')
    corrupt = auts[:-1]+bytes([auts[-1]^1])
    with pytest.raises(ValueError,match='MAC-S'): aka.resync_sqn(k,opc,RAND,corrupt,algorithm,**params)
    wrong_amf = auts[:6]+module.f1star(k,opc,RAND,seq,b'\x80\0',**params)
    with pytest.raises(ValueError): aka.resync_sqn(k,opc,RAND,wrong_amf,algorithm,**params)


def test_xor_known_bytes():
    # Also independently published in srsRAN lib/test/common/test_f12345.cc.
    k = '00112233445566778899aabbccddeeff'
    r = 'f96ae36e2d65fa8464c498ffc830380f'
    res,ck,ik,ak = xor3g.f2345(k,None,r)
    assert res.hex() == 'f97bc15d69309cf3ec5d324404edd6f0'
    assert ck.hex() == '7bc15d69309cf3ec5d324404edd6f0f9'
    assert ik.hex() == 'c15d69309cf3ec5d324404edd6f0f97b'
    assert ak.hex() == '5d69309cf3ec'
    assert xor3g.f1(k,None,r,'0000000012d9','9001').hex() == 'f97bc15d7be90cf2'
    assert tuple(x.hex() for x in xor3g.xor2g(k,r)) == ('f97bc15d','69309cf3ec5d3244')


def test_tuak_vector_dispatch():
    vector = aka.generate_vector('ab'*16,sqn=int('111111111111',16),amf='ffff',rand=b'B'*16,algorithm='tuak',op='55'*32,res_len=32)
    assert vector.xres.hex() == '657acd64'
    assert vector.autn[-8:].hex() == 'f9a54e6aeaa8618d'
    assert len(vector.autn) == 16
    with pytest.raises(ValueError): aka.generate_vector('ab'*16,'55'*32,algorithm='tuak',mac_len=128)


@pytest.mark.parametrize('kwargs',[{'sqn':-1},{'sqn':1<<48},{'amf':'x'},{'rand':b'bad'},{'algorithm':'sha1-aka'},{'op':OP}])
def test_invalid_vector(kwargs):
    with pytest.raises(ValueError): aka.generate_vector(K,OPC,**kwargs)


def test_random():
    assert len(keys.random_key()) == 32
    assert len(keys.random_key(32)) == 64
    assert keys.random_key() != keys.random_key()
    with pytest.raises(ValueError): keys.random_key(0)


def test_card_res_truncation_and_status_errors():
    full = aka.generate_vector(K,OPC,rand=RAND)
    short = aka.generate_vector(K,OPC,rand=RAND,res_len=32)
    assert short.xres == full.xres[:4]
    assert short.autn == full.autn
    response = AuthResponse('6f00','success')
    assert aka.check(full,response).kind == 'error'
    with pytest.raises(ValueError): aka.generate_vector(K,OPC,res_len=128)
