"""Hex values transcribed from TS 35.208 V18.0.0 §4.3.1–4.3.7.

https://www.etsi.org/deliver/etsi_ts/135200_135299/135208/18.00.00_60/ts_135208v180000p.pdf
Sets 1 and 2 in that specification are identical; set 7 is included to give
six distinct input sets in addition to explicitly checking both 1 and 2.
"""
import pytest
from netlabs_sim_studio.crypto import milenage as m

# K RAND SQN AMF OP OPc MAC-A MAC-S RES CK IK AK AK*
VECTORS = [
('465b5ce8b199b49faa5f0a2ee238a6bc','23553cbe9637a89d218ae64dae47bf35','ff9bb4d0b607','b9b9','cdc202d5123e20f62b6d676ac72cb318','cd63cb71954a9f4e48a5994e37a02baf','4a9ffac354dfafb3','01cfaf9ec4e871e9','a54211d5e3ba50bf','b40ba9a3c58b2a05bbf0d987b21bf8cb','f769bcd751044604127672711c6d3441','aa689c648370','451e8beca43b'),
('fec86ba6eb707ed08905757b1bb44b8f','9f7c8d021accf4db213ccff0c7f71a6a','9d0277595ffc','725c','dbc59adcb6f9a0ef735477b7fadf8374','1006020f0a478bf6b699f15c062e42b3','9cabc3e99baf7281','95814ba2b3044324','8011c48c0c214ed2','5dbdbb2954e8f3cde665b046179a5098','59a92d3b476a0443487055cf88b2307b','33484dc2136b','deacdd848cc6'),
('9e5944aea94b81165c82fbf9f32db751','ce83dbc54ac0274a157c17f80d017bd6','0b604a81eca8','9e09','223014c5806694c007ca1eeef57f004f','a64a507ae1a2a98bb88eb4210135dc87','74a58220cba84c49','ac2cc74a96871837','f365cd683cd92e96','e203edb3971574f5a94b0d61b816345d','0c4524adeac041c4dd830d20854fc46b','f0b9c08ad02e','6085a86c6f63'),
('4ab1deb05ca6ceb051fc98e77d026a84','74b0cd6031a1c8339b2b6ce2b8c4a186','e880a1b580b6','9f07','2d16c5cd1fdf6b22383584e3bef2a8d8','dcf07cbd51855290b92a07a9891e523e','49e785dd12626ef2','9e85790336bb3fa2','5860fc1bce351e7e','7657766b373d1c2138f307e3de9242f9','1c42e960d89b8fa99f2744e0708ccb53','31e11a609118','fe2555e54aa9'),
('6c38a116ac280c454f59332ee35c8c4f','ee6466bc96202c5a557abbeff8babf63','414b98222181','4464','1ba00a1a7c6700ac8c3ff3e96ad08725','3803ef5363b947c6aaa225e58fae3934','078adfb488241a57','80246b8d0186bcf1','16c8233f05a0ac28','3f8c7587fe8e4b233af676aede30ba3b','a7466cc1e6b2a1337d49d3b66e95d7b4','45b0f69ab06c','1f53cd2b1113'),
('2d609d4db0ac5bf0d2c0de267014de0d','194aa756013896b74b4a2a3b0af4539e','6bf69438c2e4','5f67','460a48385427aa39264aac8efc9e73e8','c35a0ab0bcbfc9252caff15f24efbde0','bd07d3003b9e5cc3','bcb6c2fcad152250','8c25a16cd918a1df','4cd0846020f8fa0731dd47cbdc6be411','88ab80a415f15c73711254a1d388f696','7e6455f34cf3','dc6dd01e8f15')]


@pytest.mark.parametrize('values',[VECTORS[0],*VECTORS])
def test_official_vectors(values):
    k,rand,sqn,amf,op,opc,ma,ms,res,ck,ik,ak,aks = values
    assert m.derive_opc(k,op).hex() == opc
    assert m.f1(k,opc,rand,sqn,amf).hex() == ma
    assert m.f1star(k,opc,rand,sqn,amf).hex() == ms
    assert tuple(v.hex() for v in m.f2345(k,opc,rand)) == (res,ck,ik,ak)
    assert m.f5star(k,opc,rand).hex() == aks


def test_custom_constants():
    k,rand,sqn,amf,op,opc,*_ = VECTORS[0]
    params = {**{f'r{i+1}':v for i,v in enumerate(m.DEFAULT_R)},**{f'c{i+1}':v for i,v in enumerate(m.DEFAULT_C)}}
    assert m.f1(k,opc,rand,sqn,amf,**params) == m.f1(k,opc,rand,sqn,amf)
    assert m.f2345(k,opc,rand,r2=1) != m.f2345(k,opc,rand)
    assert m.f5star(k,opc,rand,c5=b'\0'*16) != m.f5star(k,opc,rand)
    with pytest.raises(ValueError): m.f2345(k,opc,rand,r3=128)
