"""JSON REST API routes backed by the shared TaskPilot service layer."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app import auth, services
from app.database import get_db
from app.schemas import EmployeeCreate, EmployeeUpdate, TaskCreate, TaskUpdate

router = APIRouter(prefix="/api", tags=["TaskPilot API"])


@router.get("/health")
def health_check() -> dict[str, str]:
    """Simple public service health endpoint."""
    return {"status": "ok", "service": "TaskPilot"}


@router.get("/summary", dependencies=[Depends(auth.require_api_auth)])
def api_task_summary(
    upcoming_days: int = Query(default=7, ge=1, le=90),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return services.get_task_summary(db, upcoming_days=upcoming_days)


@router.get("/reports", dependencies=[Depends(auth.require_api_auth)])
def api_reports(db: Session = Depends(get_db)) -> dict[str, Any]:
    return services.get_reports_data(db)


# ---------------------------------------------------------------------------
# Tasks API
# ---------------------------------------------------------------------------


@router.get("/tasks", dependencies=[Depends(auth.require_api_auth)])
def api_list_tasks(
    search: str | None = None,
    task_status: str | None = Query(default=None, alias="status"),
    priority: str | None = None,
    department: str | None = None,
    employee_id: int | None = None,
    overdue_only: bool = False,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    tasks = services.list_tasks(
        db,
        search=search,
        status=task_status,
        priority=priority,
        department=department,
        employee_id=employee_id,
        overdue_only=overdue_only,
    )
    return [services.serialize_task(t) for t in tasks]


@router.get("/tasks/{task_id}", dependencies=[Depends(auth.require_api_auth)])
def api_get_task(task_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        task = services.get_task(db, task_id)
    except services.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return services.serialize_task(task)


@router.post("/tasks", status_code=status.HTTP_201_CREATED, dependencies=[Depends(auth.require_api_auth)])
def api_create_task(payload: TaskCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        task = services.create_task(db, payload, actor="REST API")
    except services.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except services.ServiceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return services.serialize_task(task)


@router.patch("/tasks/{task_id}", dependencies=[Depends(auth.require_api_auth)])
def api_update_task(
    task_id: int,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        task = services.update_task(db, task_id, payload, actor="REST API")
    except services.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except services.ServiceError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return services.serialize_task(task)


@router.delete("/tasks/{task_id}", dependencies=[Depends(auth.require_api_auth)])
def api_delete_task(task_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return services.delete_task(db, task_id, actor="REST API")
    except services.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Employees API
# ---------------------------------------------------------------------------


@router.get("/employees", dependencies=[Depends(auth.require_api_auth)])
def api_list_employees(
    department: str | None = None,
    search: str | None = None,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    employees = services.list_employees(db, department=department, search=search)
    return [
        services.serialize_employee(emp, services.compute_employee_task_counts(emp))
        for emp in employees
    ]


@router.post("/employees", status_code=status.HTTP_201_CREATED, dependencies=[Depends(auth.require_api_auth)])
def api_create_employee(payload: EmployeeCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        employee = services.create_employee(db, payload, actor="REST API")
    except services.ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return services.serialize_employee(employee)


@router.patch("/employees/{employee_id}", dependencies=[Depends(auth.require_api_auth)])
def api_update_employee(
    employee_id: int,
    payload: EmployeeUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        employee = services.update_employee(db, employee_id, payload, actor="REST API")
    except services.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except services.ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return services.serialize_employee(employee)


@router.delete("/employees/{employee_id}", dependencies=[Depends(auth.require_api_auth)])
def api_delete_employee(employee_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return services.delete_employee(db, employee_id, actor="REST API")
    except services.NotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Activity API
# ---------------------------------------------------------------------------


@router.get("/activity", dependencies=[Depends(auth.require_api_auth)])
def api_list_activity(
    action: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    logs = services.list_activity_logs(db, action=action, limit=limit)
    return [services.serialize_activity(log) for log in logs]
