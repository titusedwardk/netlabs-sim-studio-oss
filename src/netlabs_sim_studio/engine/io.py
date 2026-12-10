"""Small injected transport contract. Only BaseSession exposes card operations."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol
from netlabs_sim_studio.api import StudioError
from .sw import describe

Trace = Callable[[str, str, str], None]


class CardIOError(StudioError):
    """An I/O error whose text never includes command/response payloads."""
    def __init__(self, sw: str) -> None:
        self.sw = sw.lower()
        super().__init__(f'{describe(sw)} ({sw.upper()}).')


@dataclass
class FileInfo:
    """Selected file structure and conservatively interpreted access conditions."""
    structure: str
    size: int = 0
    record_len: int = 0
    record_count: int = 0
    access: dict[str, str] = field(default_factory=dict)


class CardIO(Protocol):
    """Low-level adapter; applications should use CardSession instead."""
    def set_trace(self, trace: Trace) -> None: ...
    def transmit(self, apdu: str) -> tuple[str, str]: ...
    def transmit_unrestricted(self, apdu: str) -> tuple[str, str]: ...
    def select(self, path: str) -> FileInfo: ...
    def read_binary(self) -> str: ...
    def update_binary(self, raw: str) -> None: ...
    def read_record(self, record: int) -> str: ...
    def update_record(self, record: int, raw: str) -> None: ...
    def decode(self, raw: str, record: int | None = None) -> Any: ...
    def list_tree(self) -> list[str]: ...
    def close(self) -> None: ...
