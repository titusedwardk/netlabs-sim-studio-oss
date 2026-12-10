"""Sysmo SJA2/SJA5 authentication-file programming using pySim definitions.

USIM EFs are located under ADF.USIM in pySim's actual SJA2 model. The
contract's DF.SYSTEM locations are accepted when present in the snapshot.
All changes carry secret=True and display text never includes key bytes.
"""
from __future__ import annotations
from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from pySim import sysmocom_sja2 as sysmo
from netlabs_sim_studio.api import Capability as C, ChangeSet, NotAllowed, Snapshot
from netlabs_sim_studio.codecs import pad_file
from netlabs_sim_studio.crypto import milenage
from netlabs_sim_studio.crypto._util import octets
from ._common import USIM, SYSTEM, add, need, present


def _path(snap: Snapshot, name: str) -> str:
    for prefix in (SYSTEM,USIM):
        if present(snap,prefix+name):
            return prefix+name
    raise NotAllowed(f'{name} is absent or unreadable; the planner cannot create proprietary authentication files.')


def _previous(snap: Snapshot, path: str, ef, default: dict[str,Any]) -> dict[str,Any]:
    value = need(snap,path,allow_unknown=True)
    if not value.raw:
        return deepcopy(default)
    try:
        return ef.decode_hex(value.raw)
    except Exception:
        raise ValueError(f'{path} cannot be decoded safely; authentication configuration was not planned.') from None


def _put(plan: ChangeSet, snap: Snapshot, path: str, ef, data: dict[str,Any],
         capability: C, description: str) -> None:
    try:
        raw = ef.encode_hex(data).lower()
    except Exception:
        # Construct's exception strings can contain the offending key value.
        raise ValueError(f'{path} could not encode the supplied authentication settings.') from None
    current = need(snap,path,allow_unknown=True)
    length = len(current.raw)//2 if current.raw else current.size
    if length is not None:
        raw = pad_file(raw, length)
    add(plan,snap,path,raw,capability,description,secret=True)


def plan_auth(snap: Snapshot, profile_id: str, *, algorithm: str, k: bytes | str,
              opc: bytes | str | None = None, op: bytes | str | None = None,
              milenage_constants: Mapping[str,Any] | None = None,
              sqn_config: Mapping[str,Any] | None = None, res_len: int | None = None,
              tuak_params: Mapping[str,Any] | None = None) -> ChangeSet:
    """Build sysmo key/config changes; res_len is in bytes.

    TUAK params use pySim's mac_size/ck_and_ik_size (bits) and
    num_of_keccak_iterations. OP/OPc mean TOP/TOPc (32 bytes) for TUAK.
    SQN config is a partial pySim EF.USIM_SQN dictionary merged with the
    snapshot. Constants similarly merge r1…r5/c1…c5 with current values.
    """
    if profile_id not in ('sysmo-sja2','sysmo-sja5'):
        reason = ('Key writing is unknown – probe read-only on Eastcompeace.' if profile_id == 'eastcompeace'
                  else 'Proprietary authentication-key files are supported only on sysmo SJA2/SJA5.')
        raise NotAllowed(reason)
    if snap.profile_id != profile_id:
        raise NotAllowed('The requested authentication profile does not match the snapshot profile.')
    algorithm = algorithm.lower().replace('-','_')
    if algorithm not in ('milenage','xor','tuak','comp128v1','comp128v2','comp128v3'):
        raise NotAllowed('This authentication algorithm has no verified implementation or programming definition.')
    if algorithm == 'tuak' and profile_id != 'sysmo-sja5':
        raise NotAllowed('TUAK requires sysmoISIM-SJA5; it is unavailable on SJA2.')
    if opc is not None and op is not None:
        raise ValueError('Supply either OP or OPc, never both.')
    key = octets(k,(16,32) if algorithm == 'tuak' else 16,'K')
    operator_needed = algorithm in ('milenage','tuak')
    if operator_needed and opc is None and op is None:
        raise ValueError('Milenage requires OP/OPc; TUAK requires TOP/TOPc.')
    if not operator_needed and (opc is not None or op is not None):
        raise ValueError('This algorithm does not use OP or OPc.')
    operator = octets(opc if opc is not None else op,32 if algorithm == 'tuak' else 16,'Operator key') if operator_needed else b'\0'*16
    use_opc = opc is not None
    if tuak_params is not None and algorithm != 'tuak':
        raise ValueError('TUAK parameters can be set only for TUAK.')
    if milenage_constants is not None and algorithm != 'milenage':
        raise ValueError('Milenage constants can be set only for Milenage.')
    sizes = {'milenage':(4,8),'xor':(4,16),'tuak':(4,8,16,32)}
    if res_len is not None and res_len not in sizes.get(algorithm,(4,)):
        raise ValueError('RES length is not supported by the selected algorithm (lengths are in bytes).')
    plan = ChangeSet('Update authentication keys and algorithm')
    if algorithm in ('milenage','xor','tuak'):
        ef = sysmo.EF_USIM_AUTH_KEY()
        path = _path(snap,'EF.USIM_AUTH_KEY')
        data = _previous(snap,path,ef,{'cfg':{'algorithm':'milenage','only_4bytes_res_in_3g':False,'sres_deriv_func_in_2g':1,'use_opc_instead_of_op':True},'key':b'\0'*16,'op_opc':b'\0'*16})
        cfg = {'algorithm':algorithm,'use_opc_instead_of_op':use_opc,'sres_deriv_func_in_2g':data['cfg'].get('sres_deriv_func_in_2g',1)}
        if algorithm == 'tuak':
            params = dict(tuak_params or {})
            if params.keys() - {'mac_size','ck_and_ik_size','num_of_keccak_iterations'}:
                raise ValueError('Unknown TUAK programming parameter.')
            previous_tuak = data.get('tuak_cfg',{})
            mac_size = params.get('mac_size',previous_tuak.get('mac_size',64))
            ck_size = params.get('ck_and_ik_size',previous_tuak.get('ck_and_ik_size',128))
            iterations = params.get('num_of_keccak_iterations',data.get('num_of_keccak_iterations',1))
            response_size = res_len*8 if res_len is not None else previous_tuak.get('res_size',64)
            if mac_size not in (64,128,256) or ck_size not in (128,256) or not isinstance(iterations,int) or not 1 <= iterations <= 255:
                raise ValueError('Invalid TUAK MAC/key sizes or Keccak iteration count.')
            cfg['key_length'] = len(key)*8
            data = {'cfg':cfg,'tuak_cfg':{'mac_size':mac_size,'ck_and_ik_size':ck_size,'res_size':response_size},
                    'num_of_keccak_iterations':iterations,'k':key,'op_opc':operator}
            if mac_size != 64:
                plan.warnings.append('Standard AKA AUTN uses a 64-bit MAC; larger TUAK MACs may not interoperate with the network.')
        else:
            cfg['only_4bytes_res_in_3g'] = res_len == 4 if res_len is not None else data['cfg'].get('only_4bytes_res_in_3g',False)
            data = {'cfg':cfg,'key':key,'op_opc':operator}
        _put(plan,snap,path,ef,data,C.TUAK if algorithm == 'tuak' else C.WRITE_AUTH_KEYS,'Update USIM authentication key and algorithm')
    # Update only contexts for which pySim provides an exact encoding.
    for name,cls in [('EF.USIM_AUTH_KEY_2G',sysmo.EF_USIM_AUTH_KEY_2G),('EF.SIM_AUTH_KEY',sysmo.EF_SIM_AUTH_KEY)]:
        if algorithm == 'tuak' or (algorithm == 'xor' and name == 'EF.SIM_AUTH_KEY'):
            plan.warnings.append(f'{name} remains unchanged; pySim defines no {algorithm} encoding for this context.')
            continue
        path = _path(snap,name)
        ef = cls()
        default_cfg = {'algorithm':'milenage','use_opc_instead_of_op':True,
                       'sres_deriv_func_in_2g':1,'only_4bytes_res_in_3g':False} if name.endswith('_2G') else {'algorithm':'milenage','use_opc_instead_of_op':True,'sres_deriv_func':1}
        previous = _previous(snap,path,ef,{'cfg':default_cfg,'key':b'\0'*16,'op_opc':b'\0'*16})
        cfg = previous['cfg']
        cfg.update(algorithm=algorithm,use_opc_instead_of_op=use_opc)
        _put(plan,snap,path,ef,{'cfg':cfg,'key':key,'op_opc':operator},C.WRITE_AUTH_KEYS,f'Update {name} key and algorithm')
    if algorithm.startswith('comp128'):
        plan.warnings.append('COMP128 changes 2G contexts only; the USIM 3G algorithm remains unchanged.')
    if algorithm == 'xor':
        plan.warnings.append('XOR is a conformance-test algorithm and provides no subscriber security.')
    if milenage_constants is not None:
        path,ef = _path(snap,'EF.MILENAGE_CFG'),sysmo.EF_MILENAGE_CFG()
        default = {**{f'r{i+1}':r for i,r in enumerate(milenage.DEFAULT_R)},**{f'c{i+1}':c for i,c in enumerate(milenage.DEFAULT_C)}}
        data = _previous(snap,path,ef,default)
        supplied = {name.lower():value for name,value in milenage_constants.items()}
        if supplied.keys() - default.keys():
            raise ValueError('Unknown Milenage constant name.')
        data.update(supplied)
        for i in range(1,6):
            if not isinstance(data[f'r{i}'],int) or not 0 <= data[f'r{i}'] <= 127:
                raise ValueError('Milenage rotation constants must be 0–127 bits.')
            data[f'c{i}'] = octets(data[f'c{i}'],16,f'C{i}')
        _put(plan,snap,path,ef,data,C.WRITE_MILENAGE_CONSTANTS,'Update operator-specific Milenage constants')
        plan.warnings.append('Custom Milenage constants must match the authentication server configuration.')
    if sqn_config is not None:
        path,ef = _path(snap,'EF.USIM_SQN'),sysmo.EF_USIM_SQN()
        old = need(snap,path,allow_unknown=True)
        if not old.raw:
            raise NotAllowed('Read EF.USIM_SQN before updating its sequence-number configuration.')
        data = _previous(snap,path,ef,{})
        if sqn_config.keys() - data.keys():
            raise ValueError('Unknown SQN configuration field.')
        for name,value in sqn_config.items():
            if name in ('flag1','flag2'):
                if not isinstance(value,Mapping) or value.keys() - data[name].keys():
                    raise ValueError('Unknown SQN flag name.')
                data[name].update(value)
            else:
                data[name] = value
        ind_len = data['flag1']['ind_len']
        if not isinstance(ind_len,int) or not 0 <= ind_len <= 5 or len(data['freshness']) != 1 << ind_len:
            raise ValueError('SQN freshness must contain exactly 2**ind_len counters (ind_len 0–5).')
        for number in [data['delta_max'],data['age_limit'],*data['freshness']]:
            if not isinstance(number,int) or not 0 <= number < 1<<48:
                raise ValueError('SQN counters and limits must be unsigned 48-bit integers.')
        _put(plan,snap,path,ef,data,C.WRITE_SQN_CONFIG,'Update SQN checking and freshness parameters')
        if not data['flag1']['sqn_check']:
            plan.warnings.append('SQN checking is disabled; replay protection is reduced.')
        if data['flag2']['dont_clear_amf_for_macs']:
            plan.warnings.append('MAC-S AMF clearing is disabled; standard AUTS verification expects AMF 0000.')
    return plan
