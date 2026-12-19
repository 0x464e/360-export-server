import json
import os
from importlib.util import find_spec
from pathlib import Path
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

WORKER_AVAILABLE = find_spec("export_server.worker") is not None


class Profile(BaseModel):
    stitch: Literal["ai", "optical"] = "ai"
    flowstate: bool = True
    fusion: bool = True
    accessory: int = Field(default=0, ge=-1, le=255)
    width_cap: int | None = Field(default=None, ge=1920, le=16384)
    bitrate_mode: Literal["sdk", "target", "combined"] = "sdk"
    target_mbps: float = Field(default=142, gt=0, le=1000)
    fraction: float = Field(default=0.75, gt=0, le=2)
    max_mbps: float | None = Field(default=None, gt=0, le=1000)
    full_decode: bool = False
    timezone: str | None = None
    clock_shift_minutes: int = Field(default=0, ge=-1440, le=1440)

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str | None) -> str | None:
        if value:
            try:
                ZoneInfo(value)
            except (ValueError, ZoneInfoNotFoundError) as exc:
                raise ValueError("Use an IANA timezone") from exc
        return value


class Settings(BaseModel):
    input_path: str = ""
    output_path: str = ""
    staging_path: str = ""
    shared_staging_path: str = ""
    input_marker: str = Field(default="", pattern=r"^[a-zA-Z0-9_-]{0,80}$")
    storage_id: str = Field(default="recordings", pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    staging_id: str = Field(default="staging", pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    local_worker: bool = WORKER_AVAILABLE
    default_worker: str = "local" if WORKER_AVAILABLE else "any"
    stable_seconds: int = Field(default=30, ge=0, le=86400)
    scan_seconds: int = Field(default=300, ge=5, le=86400)
    delay_seconds: int = Field(default=600, ge=0, le=86400 * 30)
    max_bytes: int = Field(default=256 * 1024**3, ge=1024, le=8 * 1024**4)
    transfer: Literal["auto", "shared-only", "transfer-only"] = "auto"
    result_transfer: Literal["auto", "shared-only", "transfer-only"] | None = None
    policy: Literal["manual", "immediate", "delayed", "scheduled"] = "manual"
    schedule_at: str = Field(default="02:00", pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    schedule_zone: str = "UTC"
    profile: Profile = Field(default_factory=Profile)

    @field_validator("schedule_zone")
    @classmethod
    def schedule_timezone(cls, value: str) -> str:
        Profile.valid_timezone(value)
        return value

    @model_validator(mode="after")
    def unique_storage_ids(self) -> Self:
        if self.storage_id == self.staging_id:
            raise ValueError("Input and staging storage IDs must differ")
        if not self.local_worker and self.default_worker == "local":
            self.default_worker = "any"
        return self


def external_settings() -> dict:
    file = os.environ.get("EXPORT360_CONFIG")
    values = json.loads(Path(file).read_text(encoding="utf-8")) if file else {}
    for key in Settings.model_fields:
        raw = os.environ.get(f"EXPORT360_{key.upper()}")
        if raw is not None:
            values[key] = json.loads(raw) if key == "profile" else raw
    if not WORKER_AVAILABLE:
        values["local_worker"] = False
    unknown = values.keys() - Settings.model_fields.keys()
    if unknown:
        raise ValueError("Unknown configuration fields")
    return values
