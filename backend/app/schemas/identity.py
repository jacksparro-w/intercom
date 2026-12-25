from datetime import date, datetime
from typing import Any, Optional
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    name: str
    description: Optional[str] = None
    is_system: bool
    permissions: list[str] = Field(default_factory=list)


class PermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    module: str
    description: str


class DepartmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    code: str
    description: Optional[str] = None
    manager_id: Optional[uuid.UUID] = None
    manager_name: Optional[str] = None
    employee_count: int = 0


class DepartmentCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    code: str = Field(..., min_length=2, max_length=32)
    description: Optional[str] = Field(default=None, max_length=500)
    manager_id: Optional[uuid.UUID] = None


class DepartmentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    manager_id: Optional[uuid.UUID] = None


class TeamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    department_id: uuid.UUID
    name: str
    description: Optional[str] = None
    leader_id: Optional[uuid.UUID] = None


class TeamCreate(BaseModel):
    department_id: uuid.UUID
    name: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    leader_id: Optional[uuid.UUID] = None


class EmployeeProfileOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    email: str
    user_status: str
    employee_code: str
    full_name: str
    department_id: Optional[uuid.UUID] = None
    department_name: Optional[str] = None
    team_id: Optional[uuid.UUID] = None
    team_name: Optional[str] = None
    manager_id: Optional[uuid.UUID] = None
    manager_name: Optional[str] = None
    designation: str
    contact_number: Optional[str] = None
    avatar_url: Optional[str] = None
    bio: Optional[str] = None
    status_text: Optional[str] = None
    availability_status: str
    is_online: bool = False
    joining_date: Optional[date] = None
    location_office: Optional[str] = None
    roles: list[str] = Field(default_factory=list)


class AuthMeResponse(BaseModel):
    id: uuid.UUID
    email: str
    status: str
    email_verified: bool
    mfa_enabled: bool
    onboarding_completed: bool
    dnd_enabled: bool
    dnd_until: Optional[datetime] = None
    roles: list[str]
    permissions: list[str]
    csrf_token: str
    profile: Optional[EmployeeProfileOut] = None
    privacy_settings: dict[str, Any]
    notification_preferences: dict[str, Any]


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    mfa_code: Optional[str] = Field(default=None, max_length=12)
    device_name: Optional[str] = Field(default="Web Browser", max_length=180)
    device_fingerprint: Optional[str] = Field(default=None, max_length=128)


class InvitationCreateRequest(BaseModel):
    email: EmailStr
    employee_code: str = Field(..., min_length=2, max_length=40)
    full_name: Optional[str] = Field(default=None, max_length=180)
    department_id: Optional[uuid.UUID] = None
    designation: Optional[str] = Field(default="Employee", max_length=140)
    role_slug: str = Field(default="employee", max_length=64)
    expires_in_days: int = Field(default=7, ge=1, le=30)


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=10, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=180)
    employee_code: str = Field(..., min_length=2, max_length=40)
    department_id: Optional[uuid.UUID] = None
    designation: str = Field(default="Software Engineer", min_length=2, max_length=140)
    manager_id: Optional[uuid.UUID] = None
    contact_number: Optional[str] = Field(default=None, max_length=40)
    joining_date: Optional[date] = None
    avatar_url: Optional[str] = Field(default=None, max_length=512)
    invite_token: Optional[str] = None


class OnboardingRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=180)
    employee_code: str = Field(..., min_length=2, max_length=40)
    department_id: Optional[uuid.UUID] = None
    designation: str = Field(..., min_length=2, max_length=140)
    manager_id: Optional[uuid.UUID] = None
    contact_number: Optional[str] = Field(default=None, max_length=40)
    joining_date: Optional[date] = None
    avatar_url: Optional[str] = Field(default=None, max_length=512)
    location_office: Optional[str] = Field(default=None, max_length=120)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=16)
    new_password: str = Field(..., min_length=10, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=16)


class MfaVerifyRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=10)


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=180)
    designation: Optional[str] = Field(default=None, min_length=2, max_length=140)
    contact_number: Optional[str] = Field(default=None, max_length=40)
    bio: Optional[str] = Field(default=None, max_length=500)
    status_text: Optional[str] = Field(default=None, max_length=140)
    availability_status: Optional[str] = Field(default=None, max_length=32)
    avatar_url: Optional[str] = Field(default=None, max_length=512)
    location_office: Optional[str] = Field(default=None, max_length=120)


class PrivacyUpdateRequest(BaseModel):
    show_contact_number: Optional[bool] = None
    show_read_receipts: Optional[bool] = None
    show_online_status: Optional[bool] = None
    story_visibility: Optional[str] = None
    allow_direct_calls: Optional[bool] = None


class NotificationPrefsUpdateRequest(BaseModel):
    direct_messages: Optional[bool] = None
    group_messages: Optional[bool] = None
    mentions: Optional[bool] = None
    calls: Optional[bool] = None
    meetings: Optional[bool] = None
    announcements: Optional[bool] = None
    polls: Optional[bool] = None
    stories: Optional[bool] = None
    browser_push: Optional[bool] = None
    dnd_enabled: Optional[bool] = None
    dnd_until: Optional[datetime] = None


class EmployeeAdminUpdateRequest(BaseModel):
    full_name: Optional[str] = None
    designation: Optional[str] = None
    department_id: Optional[uuid.UUID] = None
    team_id: Optional[uuid.UUID] = None
    manager_id: Optional[uuid.UUID] = None
    status: Optional[str] = None  # active | suspended | deactivated
    role_slugs: Optional[list[str]] = None


class RolePermissionsUpdateRequest(BaseModel):
    permission_codes: list[str]
