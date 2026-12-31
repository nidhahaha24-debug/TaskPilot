"""Pydantic validation schemas and serializers for TaskPilot."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import PRIORITY_VALUES, STATUS_VALUES

PriorityType = Literal["Low", "Medium", "High", "Urgent"]
StatusType = Literal["Pending", "In Progress", "Completed"]


def _strip_text(value: str) -> str:
    return " ".join(value.strip().split())


def _normalize_priority(value: str) -> str:
    cleaned = value.strip().lower()
    mapping = {p.lower(): p for p in PRIORITY_VALUES}
    if cleaned not in mapping:
        raise ValueError(f"Priority must be one of: {', '.join(PRIORITY_VALUES)}")
    return mapping[cleaned]


def _normalize_status(value: str) -> str:
    cleaned = value.strip().lower().replace("_", " ").replace("-", " ")
    cleaned = " ".join(cleaned.split())
    mapping = {s.lower(): s for s in STATUS_VALUES}
    if cleaned not in mapping:
        raise ValueError(f"Status must be one of: {', '.join(STATUS_VALUES)}")
    return mapping[cleaned]


# ---------------------------------------------------------------------------
# Employee Schemas
# ---------------------------------------------------------------------------


class EmployeeBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    department: str = Field(..., min_length=2, max_length=80)
    role: str | None = Field(default=None, max_length=100)

    @field_validator("name", "department")
    @classmethod
    def clean_required_text(cls, v: str) -> str:
        cleaned = _strip_text(v)
        if len(cleaned) < 2:
            raise ValueError("Must be at least 2 characters long.")
        return cleaned

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("role")
    @classmethod
    def clean_role(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = _strip_text(v)
        return cleaned or None


class EmployeeCreate(EmployeeBase):
    pass


class EmployeeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    email: EmailStr | None = None
    department: str | None = Field(default=None, min_length=2, max_length=80)
    role: str | None = Field(default=None, max_length=100)

    @field_validator("name", "department")
    @classmethod
    def clean_optional_text(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = _strip_text(v)
        if len(cleaned) < 2:
            raise ValueError("Must be at least 2 characters long.")
        return cleaned

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, v: EmailStr | None) -> str | None:
        if v is None:
            return None
        return str(v).strip().lower()

    @field_validator("role")
    @classmethod
    def clean_role(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = _strip_text(v)
        return cleaned or None


class EmployeeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    department: str
    role: str | None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Task Schemas
# ---------------------------------------------------------------------------


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    description: str = Field(default="", max_length=4000)
    employee_id: int | None = Field(default=None, ge=1)
    department: str = Field(..., min_length=2, max_length=80)
    priority: str = Field(default="Medium")
    status: str = Field(default="Pending")
    due_date: date | None = None

    @field_validator("title", "department")
    @classmethod
    def clean_required(cls, v: str) -> str:
        cleaned = _strip_text(v)
        if len(cleaned) < 2:
            raise ValueError("Must be at least 2 characters long.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str | None) -> str:
        return (v or "").strip()

    @field_validator("priority")
    @classmethod
    def validate_priority(cls, v: str) -> str:
        return _normalize_priority(v)

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str) -> str:
        return _normalize_status(v)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    employee_id: int | None = None
    department: str | None = Field(default=None, min_length=2, max_length=80)
    priority: str | None = None
    status: str | None = None
    due_date: date | None = None

    @field_validator("title", "department")
    @classmethod
    def clean_optional(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = _strip_text(v)
        if len(cleaned) < 2:
            raise ValueError("Must be at least 2 characters long.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return v.strip()

    @field_validator("employee_id")
    @classmethod
    def validate_employee_id(cls, v: int | None) -> int | None:
        if v is not None and v < 1:
            raise ValueError("employee_id must be a positive integer.")
        return v

    @field_validator("priority")
    @classmethod
    def validate_priority(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _normalize_priority(v)

    @field_validator("status")
    @classmethod
    def validate_status(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _normalize_status(v)


class TaskRead(BaseModel):
    id: int
    title: str
    description: str
    employee_id: int | None
    assignee_name: str | None
    department: str
    priority: str
    status: str
    due_date: date | None
    is_overdue: bool
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ActivityLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    task_id: int | None
    task_title: str
    action: str
    actor: str
    details: str
    created_at: datetime
