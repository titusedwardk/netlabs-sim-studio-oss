from __future__ import annotations
import pytest
from pySim import sysmocom_sja2 as sysmo
from netlabs_sim_studio.api import Snapshot,FileValue
from netlabs_sim_studio import codecs as c

U = 'MF/ADF.USIM/'
I = 'MF/ADF.ISIM/'
F = U+'DF.5GS/'
S = 'MF/DF.SYSTEM/'


@pytest.fixture(autouse=True)
def isolated_home(monkeypatch,tmp_path):
    monkeypatch.setenv('NETLABS_SIM_STUDIO_HOME',str(tmp_path))


@pytest.fixture
def snapshot_factory():
    def make(profile='sysmo-sja2',fiveg=False):
        snap = Snapshot('8988211000000000000',profile,'00','2026-01-01T00:00:00Z','0.1')
        def transparent(path,raw,secret=False):
            snap.files[path] = FileValue(path,'transparent',raw=raw,sw='9000',secret=secret)
        def records(path,values):
            snap.files[path] = FileValue(path,'linear_fixed',records=values,sw='9000')
        for name,raw in {'IMSI':c.encode_imsi('641200000000178'),'AD':'00000002','ACC':'0001',
                         'SPN':c.encode_spn('OLD',1),'UST':'00'*(17 if fiveg else 12),
                         'HPLMNwAcT':c.encode_plmn('641','20')+'c8c0'+'130062c8c0',
                         'OPLMNwAcT':c.encode_plmn('641','20')+'c8c0'+'ff'*5,
                         'PLMNwAcT':c.encode_plmn('641','20')+'c8c0'+'ff'*5,
                         'EHPLMN':'ff'*6,'FPLMN':'00f110'+'ff'*9,
                         'LOCI':'ff'*10+'03','PSLOCI':'ff'*13+'02','EPSLOCI':'ff'*17+'02'}.items():
            transparent(U+'EF.'+name,raw)
        transparent('MF/EF.ICCID','988812010000000000f0')
        records(U+'EF.MSISDN',[c.encode_msisdn('+256700000000','My line')])
        for name,kind,text in [('IMPI','impi','old@ims.example'),('DOMAIN','domain','ims.example')]:
            transparent(I+'EF.'+name,c.encode_isim(kind,text,64))
        records(I+'EF.IMPU',[c.encode_impu('sip:old@ims.example',64),'ff'*64])
        records(I+'EF.P-CSCF',[c.encode_pcscf('192.0.2.1',32),'ff'*32])
        transparent(I+'EF.IST','000000')
        transparent(U+'EF.EST','00')
        auth = {'cfg':{'only_4bytes_res_in_3g':False,'sres_deriv_func_in_2g':1,'use_opc_instead_of_op':True,'algorithm':'milenage'},'key':b'\x11'*16,'op_opc':b'\x22'*16}
        for name,cls in [('EF.USIM_AUTH_KEY',sysmo.EF_USIM_AUTH_KEY),('EF.USIM_AUTH_KEY_2G',sysmo.EF_USIM_AUTH_KEY_2G),('EF.SIM_AUTH_KEY',sysmo.EF_SIM_AUTH_KEY)]:
            data = {**auth,'cfg':dict(auth['cfg'])}
            if name == 'EF.SIM_AUTH_KEY':
                data['cfg'] = {'sres_deriv_func':1,'use_opc_instead_of_op':True,'algorithm':'milenage'}
            raw = cls().encode_hex(data)
            transparent(S+name,c.pad_file(raw,67) if fiveg and name == 'EF.USIM_AUTH_KEY' else raw,True)
        transparent(S+'EF.MILENAGE_CFG',sysmo.EF_MILENAGE_CFG._test_de_encode[0][0],True)
        transparent(S+'EF.USIM_SQN',sysmo.EF_USIM_SQN._test_de_encode[0][0],True)
        if fiveg:
            transparent(F+'EF.5GS3GPPLOCI','ff'*19+'02')
            transparent(F+'EF.SUCI_Calc_Info',c.pad_file('a000a100',128))
            transparent(F+'EF.Routing_Indicator','ffffffff')
        return snap
    return make
