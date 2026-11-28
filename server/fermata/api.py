"""The REST API's one router: the fermata/routes/ routers, in /openapi.json's
order. Import anything else from the module defining it, so a monkeypatch
lands where the name is looked up."""

from fastapi import APIRouter

from .library_ops import sweep_stale_upload_files
from .routes import (
    instruments as _instruments,
    library as _library,
    meta as _meta,
    portability as _portability,
    practice as _practice,
    proof as _proof,
    scores as _scores,
    setlists as _setlists,
    settings as _settings,
    trainer as _trainer,
    transcription as _transcription,
)

__all__ = ["router", "sweep_stale_upload_files"]

router = APIRouter()
for _area in (
    _meta,
    _settings,
    _instruments,
    _scores,
    _practice,
    _transcription,
    _proof,
    _library,
    _portability,
    _trainer,
    _setlists,
):
    router.include_router(_area.router)
del _area
