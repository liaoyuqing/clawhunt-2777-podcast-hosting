"""Shared FastAPI dependencies."""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.cache import ModeCache, get_mode_cache
from app.config import Settings, get_settings
from app.db import get_session

DbSession = Annotated[Session, Depends(get_session)]
Cache = Annotated[ModeCache, Depends(get_mode_cache)]
AppSettings = Annotated[Settings, Depends(get_settings)]