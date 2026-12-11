from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from expenses.core.response_model import OutModel
from expenses.schemas.common import StatusOut


class AdminInfoOut(OutModel):
    app_version: str
    environment: str
    db_path: str
    db_size_mb: float
    db_modified: Optional[datetime] = None
    log_path: str
    log_size_mb: float
    log_modified: Optional[datetime] = None
    log_retained_files: int
    users_count: int


class AdminSystemHealthOut(OutModel):
    cpu_temp_celsius: Optional[float] = None
    cpu_load_percent: float
    ram_used_bytes: int
    ram_total_bytes: int
    disk_used_bytes: int
    disk_total_bytes: int
    disk_free_bytes: int
    db_size_bytes: int
    receipts_size_bytes: int
    status: Literal["healthy", "warm", "critical"]
    status_reason: Optional[str] = None


class AdminLogsResponseOut(OutModel):
    entries: list[dict[str, Any]]
    next_cursor: Optional[str] = None


class AdminPurgeDeletedIn(BaseModel):
    days: int = Field(default=30, ge=1)


class SystemHealthValidationOverrideOut(OutModel):
    profile: Optional[Literal["healthy", "warm", "critical"]] = None


class AdminPurgeDeletedOut(StatusOut):
    count: int
    attachments_count: int


class AdminPurgeDeletedPreviewOut(OutModel):
    count: int


class AdminRebuildRollupsOut(StatusOut):
    rebuilt_users: int


class AdminRecurringCatchUpOut(StatusOut):
    advanced_rules: int
    overdue_rules: int
    updated: bool
