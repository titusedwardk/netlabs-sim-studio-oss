"""Eastcompeace identity and read-only proprietary layout probe."""
from __future__ import annotations
from typing import TYPE_CHECKING
from .base import Profile
if TYPE_CHECKING:
    from ..base import BaseSession


class EastcompeaceProfile(Profile):
    id = 'eastcompeace'
    name = 'Eastcompeace'
    prefixes = ('892562',)

    def probe_read_only(self, session: BaseSession) -> list[str]:
        """SELECT known proprietary candidates only; never VERIFY, READ secrets, or write.

        This is a bounded probe, not an exhaustive scan of all 65536 file IDs.
        Returned paths are the selectable candidates, including model-known children.
        """
        candidates = set(session.list_tree())
        candidates.update(('MF/a515', 'MF/7f10', 'MF/7f20', 'MF/7f80', 'MF/7fff'))
        return sorted(p for p in candidates if ('DF.SYSTEM' in p or 'AUTH_KEY' in p or p.rsplit('/', 1)[-1].lower() in
                      ('a515', '7f10', '7f20', '7f80', '7fff')) and session.file_info(p) is not None)
