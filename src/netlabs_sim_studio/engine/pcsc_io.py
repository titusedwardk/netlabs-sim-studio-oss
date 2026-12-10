"""pySim-backed CardIO. Importing this module never creates a PC/SC context.

Only open_session() constructs/connects a real link. Tests inject replay links and
runtimes. ADM/PIN credentials use one TPDU, bypassing pySim retry/case handling.
"""
from __future__ import annotations

import argparse
import logging
from typing import Any, Callable

from netlabs_sim_studio.api import CardInfo, CardRemoved, ReaderInfo
from .base import BaseSession
from .catalog import canonical
from .io import CardIOError, FileInfo, Trace
from .profiles import detect


class _Tracer:
    def __init__(self, owner: PcscCardIO) -> None:
        self.owner = owner

    def trace_command(self, command: str) -> None:
        # Publish completed exchanges in trace_response only.
        return None

    def trace_response(self, command: str, sw: str, response: str) -> None:
        self.owner._trace(command, response, sw)

    def trace_reset(self) -> None:
        # Reset contains no command/response payload to log.
        return None


class PcscCardIO:
    """Adapt pySim RuntimeState selection/decoding and SimCardCommands file I/O."""
    def __init__(self, link: Any, *, runtime_factory: Callable[..., Any] | None = None) -> None:
        from pySim.commands import SimCardCommands
        from pySim.cards import UiccCardBase
        from pySim.runtime import RuntimeState
        from pySim.ts_102_221 import CardProfileUICC
        from pySim.ts_31_102 import CardApplicationUSIM
        from pySim.ts_31_103 import CardApplicationISIM
        from pySim.sysmocom_sja2 import SysmocomSJA2
        # pySim's T=0 debug logger includes complete TPDU payloads by default.
        # Our dedicated masked tracer is the sole APDU log channel for this app.
        logging.getLogger('pySim.transport').disabled = True
        self.link = link
        self._trace: Trace = lambda command, response, sw: None
        self.link.apdu_tracer = _Tracer(self)
        self.commands = SimCardCommands(link)
        profile = CardProfileUICC()
        profile.addons = []  # UICC/USIM/ISIM only; no legacy radio application probing.
        profile.add_application(CardApplicationUSIM())
        profile.add_application(CardApplicationISIM())
        self.runtime = self._run(lambda: (runtime_factory or RuntimeState)(UiccCardBase(self.commands), profile))
        # Static definitions only. File presence still requires successful SELECT.
        SysmocomSJA2.add_files(self.runtime)
        self.lchan = self.runtime.lchan[0]
        self._access_cache: dict[str, dict[str, str]] = {}
        self.runtime.conserve_write = False  # policy owns read-before-write and read-back

    def _run(self, operation: Callable[[], Any]) -> Any:
        from pySim.exceptions import SwMatchError
        try:
            return operation()
        except SwMatchError as exc:
            raise CardIOError(exc.sw_actual) from None
        except (CardIOError, CardRemoved):
            raise
        except Exception:
            # pySim exceptions can embed full command or expected/actual secret data.
            raise CardRemoved('Card transport failed or the card was removed.') from None

    def set_trace(self, trace: Trace) -> None:
        """Install the policy layer's masking tracer, replacing any existing tracer."""
        self._trace = trace

    def transmit(self, apdu: str) -> tuple[str, str]:
        """Send raw security commands once; ordinary APDUs use pySim framing."""
        if apdu[2:4].lower() in ('20', '24', '26', '28', '2c'):
            # T=0 transports require P3=00 for case 1. Never use verify_chv/verify_adm,
            # or the T=0 wrapper's automatic 6C retry, for a credential attempt.
            wire = apdu + '00' if len(apdu) == 8 and getattr(self.link, 'protocol', 0) == 0 else apdu
            data, sw = self._run(lambda: self.link.send_tpdu(wire))
            self._trace(apdu, data, sw)
        else:
            # AUTHENTICATE has a response and must be framed as case 4 (Le=00).
            wire = apdu + '00' if apdu.startswith('00880081') and len(apdu) == 78 else apdu
            data, sw = self._run(lambda: self.link.send_apdu(wire))
        return data.lower(), sw.lower()

    def transmit_unrestricted(self, apdu: str) -> tuple[str, str]:
        """Send one TPDU without automatic GET RESPONSE, 6C retry, or case rewriting."""
        wire = apdu + '00' if len(apdu) == 8 and getattr(self.link, 'protocol', 0) == 0 else apdu
        data, sw = self._run(lambda: self.link.send_tpdu(wire))
        self._trace(apdu, data, sw)
        return data.lower(), sw.lower()

    def _access(self, path: str, fcp: dict) -> dict[str, str]:
        if path in self._access_cache:
            return dict(self._access_cache[path])
        from pySim.ts_102_221 import EF_ARR
        result: dict[str, str] = {}
        reference = fcp.get('security_attrib_referenced')
        if reference:
            fid = reference['ef_arr_file_id']
            fid = fid.hex() if isinstance(fid, bytes) else fid
            parent = path.rsplit('/', 1)[0]
            try:
                self._run(lambda: self.lchan.select(parent + '/' + fid))
                raw, _sw = self._run(lambda: self.lchan.read_record(reference['ef_arr_record_nr']))
                rules = EF_ARR.flatten(EF_ARR().decode_record_hex(raw, reference['ef_arr_record_nr']))
                for operation, condition in rules.items():
                    mode = {'read_search_compare': 'read', 'update_erase': 'update',
                            'read_binary': 'read', 'read_record': 'read',
                            'update_binary': 'update', 'update_record': 'update'}.get(operation, operation)
                    normalized = {'always': 'ALW', 'never': 'NEV', 'ADM1': 'ADM1', 'PIN1': 'PIN1', 'PIN2': 'PIN2', 'UPIN': 'UPIN'}.get(str(condition), 'unknown')
                    result[mode] = normalized
            except (CardIOError, CardRemoved, ValueError, KeyError, TypeError):
                # Unreadable/compound rules remain unknown; policy does not invent ALW.
                pass
            finally:
                self._run(lambda: self.lchan.select(path))
        self._access_cache[path] = result
        return dict(result)

    def select(self, path: str) -> FileInfo:
        """Select a canonical model path and extract file metadata and referenced ARR."""
        from pySim.filesystem import CardDF
        path = canonical(path)
        # A symbolic path missing from this runtime (e.g. an absent application)
        # is a file-not-found result, not a transport failure. Numeric probes remain allowed.
        if path not in self.list_tree():
            leaf = path.rsplit('/', 1)[-1]
            if len(leaf) != 4 or any(c not in '0123456789abcdefABCDEF' for c in leaf):
                raise CardIOError('6a82')
        try:
            fcp = self._run(lambda: self.lchan.select(path)) or {}
        except CardRemoved:
            # Do not turn transport loss into a claimed missing EF.
            raise
        file = self.lchan.selected_file
        structure = 'df' if isinstance(file, CardDF) else self.lchan.selected_file_structure()
        descriptor = fcp.get('file_descriptor', {})
        return FileInfo(structure, fcp.get('file_size', 0), descriptor.get('record_len', 0),
                        descriptor.get('num_of_rec', 0), self._access(path, fcp))

    def read_binary(self) -> str:
        """Read a transparent EF with pySim's chunking and length handling."""
        return self._run(self.lchan.read_binary)[0].lower()

    def update_binary(self, raw: str) -> None:
        """Update one EF; verification is exclusively the BaseSession policy's job."""
        self._run(lambda: self.lchan.update_binary(raw))

    def read_record(self, record: int) -> str:
        """Read one 1-based record."""
        return self._run(lambda: self.lchan.read_record(record))[0].lower()

    def update_record(self, record: int, raw: str) -> None:
        """Update one record without helper retries or implicit verification."""
        self._run(lambda: self.lchan.update_record(record, raw))

    def decode(self, raw: str, record: int | None = None) -> Any:
        """Decode using the currently selected pySim file definition."""
        file = self.lchan.selected_file
        return file.decode_hex(raw) if record is None else file.decode_record_hex(raw, record)

    def list_tree(self) -> list[str]:
        """List static model paths; SELECT/read_all distinguish absent files."""
        from pySim.filesystem import CardDF
        result = []
        def visit(file, path):
            result.append(path)
            if isinstance(file, CardDF):
                for child in file.children.values():
                    visit(child, path + '/' + child.name)
        visit(self.runtime.mf, 'MF')
        for app in self.runtime.mf.applications.values():
            visit(app, 'MF/' + app.name)
        return sorted(result)

    def close(self) -> None:
        """Disconnect the injected link."""
        try:
            self.link.disconnect()
        except Exception:
            # Cleanup is idempotent even when removal already disconnected the link.
            return None


def open_session(reader: ReaderInfo, profile_override: str | None = None, *, link_factory: Callable[..., Any] | None = None) -> BaseSession:
    """Explicitly connect a PC/SC link and detect card family using read-only evidence."""
    if link_factory is None:
        from pySim.transport.pcsc import PcscSimLink
        link_factory = PcscSimLink
    link = link_factory(argparse.Namespace(pcsc_dev=reader.index, pcsc_shared=False))
    try:
        link.connect()
        io = PcscCardIO(link)
        iccid = None
        try:
            io.select('MF/EF.ICCID')
            value = io.decode(io.read_binary())
            iccid = value.get('iccid')
        except CardIOError:
            pass
        def present(path):
            try:
                io.select(path)
                return True
            except CardIOError:
                return False
        probes = {'system': present('MF/DF.SYSTEM'), 'fiveg': present('MF/ADF.USIM/DF.5GS'),
                  'isim': present('MF/ADF.ISIM'), 'usim': present('MF/ADF.USIM')}
        atr = link.get_atr().upper()
        profile = detect(iccid, atr, probes, profile_override)
        apps = [name for key, name in (('usim', 'ADF.USIM'), ('isim', 'ADF.ISIM')) if probes[key]]
        info = CardInfo(reader, atr, iccid, profile.id, profile.name, apps, probes['fiveg'], profile_override is not None)
        return BaseSession(io, info, profile)
    except Exception:
        try:
            link.disconnect()
        except Exception:
            pass
        raise
