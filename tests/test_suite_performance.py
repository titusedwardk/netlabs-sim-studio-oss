"""Retain a full-cost cryptographic check while workflow tests use cheaper scrypt."""
import json
import struct

import pytest

from netlabs_sim_studio.api import CardSecrets
from netlabs_sim_studio.vault import open_vault


@pytest.mark.parametrize('vault_kdf_cost', [None], indirect=True)
def test_production_vault_kdf_round_trip(vault_kdf_cost):
    assert vault_kdf_cost == 2**17
    vault = open_vault()
    vault.set_enabled(True, 'synthetic production-cost test passphrase')
    vault.put(CardSecrets('8900000000000000001', ki='01' * 16))
    data = vault.path.read_bytes()
    size = struct.unpack('>I', data[5:9])[0]
    header = json.loads(data[9:9 + size])
    assert (header['kdf'], header['n'], header['r'], header['p']) == ('scrypt', 2**17, 8, 1)
    vault.lock()
    vault.unlock('synthetic production-cost test passphrase')
    assert vault.get('8900000000000000001').ki == '01' * 16
    vault.lock()
