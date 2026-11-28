"""System routes: whether the process is up, which build is running, and who
a trusted reverse proxy says is asking."""

from fastapi import APIRouter, Request

from .. import config, version as version_info
from ..api_models import HealthOut, MeOut, VersionOut
from ._common import TAG_AUTH, TAG_SYSTEM

router = APIRouter(prefix="/api")


@router.get("/health", tags=[TAG_SYSTEM], response_model=HealthOut)
def health():
    """Whether the process is up and answering requests at all."""
    return {"status": "ok"}


@router.get("/version", tags=[TAG_SYSTEM], response_model=VersionOut)
def get_version():
    """Which build is actually running: its version, commit and build time."""
    return version_info.info()


@router.get("/me", tags=[TAG_AUTH], response_model=MeOut)
def get_me(request: Request):
    """The identity a trusted reverse proxy vouched for, if any; nothing acts on it.
    With proxy auth off the answer is `{"enabled": false, "username": null}`."""
    username = getattr(request.state, "fermata_username", None)
    return {"enabled": bool(config.AUTH_HEADER), "username": username}
