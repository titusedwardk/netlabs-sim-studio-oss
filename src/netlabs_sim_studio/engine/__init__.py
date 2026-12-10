"""Safe card programming engine. Import and service construction never open hardware."""
from __future__ import annotations
from netlabs_sim_studio.api import CardService


def create_service() -> CardService:
    """Construct a lazy real PC/SC service; only its explicit methods access PC/SC."""
    from .transport import PcscCardService
    return PcscCardService()
