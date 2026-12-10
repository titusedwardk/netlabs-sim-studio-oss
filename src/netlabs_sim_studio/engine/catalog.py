"""Use pySim's file model and codecs without opening any transport."""
from __future__ import annotations
from functools import lru_cache
from typing import Any

ALIASES = {
    'MF/ADF.ISIM/EF.PCSCF': 'MF/ADF.ISIM/EF.P-CSCF',
    **{'MF/DF.SYSTEM/EF.' + n: 'MF/ADF.USIM/EF.' + n
       for n in ('USIM_AUTH_KEY', 'USIM_AUTH_KEY_2G', 'USIM_SQN')},
    **{'MF/DF.SYSTEM/EF.' + n: 'MF/ADF.ISIM/EF.' + n
       for n in ('ISIM_AUTH_KEY', 'ISIM_AUTH_KEY_2G')},
}


def canonical(path: str) -> str:
    """Resolve API-friendly aliases to the physical pySim file locations."""
    return ALIASES.get(path, path)


@lru_cache(maxsize=1)
def definitions() -> dict[str, Any]:
    """Construct a standards/sysmocom file dictionary using only static pySim objects."""
    from types import SimpleNamespace
    from pySim.filesystem import CardMF, CardDF
    from pySim.ts_102_221 import CardProfileUICC
    from pySim.ts_31_102 import CardApplicationUSIM
    from pySim.ts_31_103 import CardApplicationISIM
    from pySim.sysmocom_sja2 import SysmocomSJA2
    profile = CardProfileUICC()
    mf = CardMF(profile=profile)
    mf.add_files(profile.files_in_mf)
    for app in (CardApplicationUSIM(), CardApplicationISIM()):
        mf.add_application_df(app.adf)
    SysmocomSJA2.add_files(SimpleNamespace(mf=mf))
    result = {}
    def visit(file, path):
        result[path] = file
        if isinstance(file, CardDF):
            for child in file.children.values():
                visit(child, path + '/' + child.name)
    visit(mf, 'MF')
    for app in mf.applications.values():
        visit(app, 'MF/' + app.name)
    for alias, target in ALIASES.items():
        result[alias] = result[target]
    return result


def decode(path: str, raw: str, record: int | None = None) -> Any:
    """Decode via the matching pySim file class, falling back to raw hex for unknown EFs."""
    file = definitions().get(path)
    if file is None:
        return {'raw': raw}
    return file.decode_hex(raw) if record is None else file.decode_record_hex(raw, record)
