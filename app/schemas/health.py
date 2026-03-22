from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    service: str
    status: Literal["ok", "degraded"]
    database: Literal["up", "down"]
    timestamp: dt.datetime
