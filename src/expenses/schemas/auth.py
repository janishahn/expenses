from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from expenses.core.response_model import OutModel


class AuthCredentialsIn(BaseModel):
    username: str = Field(..., min_length=1, max_length=80)
    password: str = Field(..., min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_non_blank_credentials(self):
        normalized_username = self.username.strip()
        if not normalized_username:
            raise ValueError("Username cannot be blank")
        if not self.password.strip():
            raise ValueError("Password cannot be blank")
        self.username = normalized_username
        return self


class MobileAuthCredentialsIn(AuthCredentialsIn):
    device_id: str = Field(..., min_length=1, max_length=120)
    device_name: str = Field(..., min_length=1, max_length=120)

    @model_validator(mode="after")
    def validate_device_fields(self):
        self.device_id = self.device_id.strip()
        self.device_name = self.device_name.strip()
        if not self.device_id:
            raise ValueError("Device ID cannot be blank")
        if not self.device_name:
            raise ValueError("Device name cannot be blank")
        return self


class MobileSessionOut(OutModel):
    id: int
    device_id: str
    device_name: str
    created_at: datetime
    last_used_at: Optional[datetime] = None
    expires_at: datetime
    revoked_at: Optional[datetime] = None
    elevated_until: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


# Destinations a user can put in the phone tab bar. More stays last, outside it;
# clients hide destinations of a module that is off.
PhoneTab = Literal[
    "dashboard",
    "transactions",
    "budgets",
    "insights",
    "forecast",
    "recurring",
    "templates",
    "rules",
    "categories",
    "tags",
    "what-if",
    "reconcile",
    "reports",
    "digest",
    "assistant",
    "portfolio",
    "portfolio-activity",
    "portfolio-dividends",
    "portfolio-year",
]


class AuthUserOut(OutModel):
    id: int
    username: str
    is_admin: bool
    expenses_enabled: bool
    portfolio_enabled: bool
    phone_tabs: Optional[list[PhoneTab]]


class MobileAuthIdentityOut(OutModel):
    authenticated: bool
    user: Optional[AuthUserOut] = None
    token: Optional[str] = None
    session: Optional[MobileSessionOut] = None


class AuthenticatedOut(OutModel):
    authenticated: bool


class AuthIdentityOut(AuthenticatedOut):
    user: Optional[AuthUserOut] = None


class AuthSignupOut(OutModel):
    created: bool
    user: AuthUserOut


class AuthBootstrapStatusOut(OutModel):
    setup_required: bool
    setup_allowed: bool
    setup_token_required: bool
    signup_allowed: bool
    ai_features: list[str]
    authenticated: bool
    user: Optional[AuthUserOut] = None
    uncategorized_count: Optional[int] = None


class CsrfTokenOut(OutModel):
    token: str


class MobileStatusOut(OutModel):
    app: str
    version: str
    setup_required: bool
    setup_token_required: bool
    signup_allowed: bool
    timezone: str
    receipt_max_bytes: int
    ai_features: list[str]


class MobileSessionsResponseOut(OutModel):
    sessions: list[MobileSessionOut]


class AdminElevationOut(OutModel):
    elevated: bool
    elevated_until: Optional[datetime] = None


class AdminElevationIn(BaseModel):
    password: str = Field(..., min_length=1, max_length=512)

    @model_validator(mode="after")
    def validate_non_blank_password(self):
        if not self.password.strip():
            raise ValueError("Password cannot be blank")
        return self
