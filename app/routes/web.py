"""Server-rendered Jinja2 web routes for the TaskPilot SaaS interface."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import Session

from app import auth, services
from app.database import get_db
from app.schemas import EmployeeCreate, EmployeeUpdate, TaskCreate, TaskUpdate

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

auth_router = APIRouter(tags=["Authentication"])
router = APIRouter(tags=["Web Interface"], dependencies=[Depends(auth.require_web_auth)])


def _format_pydantic_error(exc: PydanticValidationError) -> str:
    parts = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", ()))
        msg = err.get("msg", "Invalid input")
        parts.append(f"{loc.capitalize()}: {msg}" if loc else msg)
    return " | ".join(parts)


def _redirect(path: str, *, success: str | None = None, error: str | None = None) -> RedirectResponse:
    params = []
    if success:
        params.append(f"success={quote_plus(success)}")
    if error:
        params.append(f"error={quote_plus(error)}")
    url = f"{path}?{'&'.join(params)}" if params else path
    return RedirectResponse(url=url, status_code=status.HTTP_303_SEE_OTHER)


def _parse_optional_int(raw: str | None) -> int | None:
    if raw is None or not raw.strip():
        return None
    return int(raw.strip())


def _parse_optional_date(raw: str | None) -> date | None:
    if raw is None or not raw.strip():
        return None
    return date.fromisoformat(raw.strip())


def _base_context(request: Request, active_page: str, page_title: str, db: Session) -> dict[str, Any]:
    cfg = auth.load_auth_settings()
    current_user = auth.verify_session_token(
        request.cookies.get(auth.SESSION_COOKIE_NAME), cfg
    )
    return {
        "request": request,
        "active_page": active_page,
        "page_title": page_title,
        "flash_success": request.query_params.get("success"),
        "flash_error": request.query_params.get("error"),
        "today": date.today(),
        "options": services.get_filter_options(db),
        "auth_enabled": cfg.auth_enabled,
        "current_user": current_user,
    }


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


@auth_router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str | None = None):
    cfg = auth.load_auth_settings()
    safe_next = auth.safe_next_url(next)
    if not cfg.auth_enabled:
        return RedirectResponse(url=safe_next, status_code=status.HTTP_303_SEE_OTHER)

    existing_user = auth.verify_session_token(
        request.cookies.get(auth.SESSION_COOKIE_NAME), cfg
    )
    if existing_user is not None:
        return RedirectResponse(url=safe_next, status_code=status.HTTP_303_SEE_OTHER)

    return templates.TemplateResponse(
        request,
        "login.html",
        {"request": request, "next_url": safe_next, "error": None, "username": ""},
    )


@auth_router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
):
    cfg = auth.load_auth_settings()
    safe_next = auth.safe_next_url(next)
    if not cfg.auth_enabled:
        return RedirectResponse(url=safe_next, status_code=status.HTTP_303_SEE_OTHER)

    auth.verify_same_origin(request)
    if not auth.verify_admin_credentials(username.strip(), password, cfg):
        return templates.TemplateResponse(
            request,
            "login.html",
            {
                "request": request,
                "next_url": safe_next,
                "error": "Invalid username or password.",
                "username": username.strip(),
            },
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    response = RedirectResponse(url=safe_next, status_code=status.HTTP_303_SEE_OTHER)
    auth.set_session_cookie(response, cfg.admin_username, cfg)
    return response


@auth_router.post("/logout")
def logout_submit(request: Request) -> RedirectResponse:
    cfg = auth.load_auth_settings()
    if cfg.auth_enabled:
        auth.verify_same_origin(request)
    response = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    auth.clear_session_cookie(response, cfg)
    return response


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def dashboard_page(request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    ctx = _base_context(request, "dashboard", "Dashboard", db)
    ctx["dashboard"] = services.get_dashboard_data(db)
    ctx["employees"] = services.list_employees(db)
    return templates.TemplateResponse(request, "dashboard.html", ctx)


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------


@router.get("/tasks", response_class=HTMLResponse)
def tasks_page(
    request: Request,
    search: str | None = None,
    status_filter: str | None = None,
    priority: str | None = None,
    department: str | None = None,
    employee_id: str | None = None,
    overdue_only: str | None = None,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    parsed_emp_id: int | None = None
    if employee_id and employee_id.strip().isdigit():
        parsed_emp_id = int(employee_id.strip())
    is_overdue_only = (overdue_only or "").lower() in ("1", "true", "on", "yes")
    effective_status = request.query_params.get("status", status_filter)

    tasks = services.list_tasks(
        db,
        search=search,
        status=effective_status,
        priority=priority,
        department=department,
        employee_id=parsed_emp_id,
        overdue_only=is_overdue_only,
    )
    employees = services.list_employees(db)

    ctx = _base_context(request, "tasks", "Tasks", db)
    ctx.update(
        {
            "tasks": tasks,
            "employees": employees,
            "filters": {
                "search": search or "",
                "status": effective_status or "",
                "priority": priority or "",
                "department": department or "",
                "employee_id": parsed_emp_id,
                "overdue_only": is_overdue_only,
            },
        }
    )
    return templates.TemplateResponse(request, "tasks.html", ctx)


@router.post("/tasks/create")
def create_task_action(
    title: str = Form(...),
    description: str = Form(""),
    employee_id: str = Form(""),
    department: str = Form(...),
    priority: str = Form("Medium"),
    task_status: str = Form("Pending", alias="status"),
    due_date: str = Form(""),
    next_url: str = Form("/tasks"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    safe_next = auth.safe_next_url(next_url, fallback="/tasks")
    try:
        payload = TaskCreate(
            title=title,
            description=description,
            employee_id=_parse_optional_int(employee_id),
            department=department,
            priority=priority,
            status=task_status,
            due_date=_parse_optional_date(due_date),
        )
        task = services.create_task(db, payload, actor="Web Dashboard")
        return _redirect(safe_next, success=f"Task '{task.title}' created.")
    except PydanticValidationError as exc:
        return _redirect(safe_next, error=_format_pydantic_error(exc))
    except (services.ServiceError, ValueError) as exc:
        return _redirect(safe_next, error=str(exc))


@router.get("/tasks/{task_id}", response_class=HTMLResponse)
def task_detail_page(task_id: int, request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    try:
        task = services.get_task(db, task_id)
    except services.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    ctx = _base_context(request, "tasks", task.title, db)
    ctx.update(
        {
            "task": task,
            "employees": services.list_employees(db),
            "activity_logs": services.list_activity_logs(db, task_id=task.id, limit=30),
        }
    )
    return templates.TemplateResponse(request, "task_detail.html", ctx)


@router.post("/tasks/{task_id}/update")
def update_task_action(
    task_id: int,
    title: str = Form(...),
    description: str = Form(""),
    employee_id: str = Form(""),
    department: str = Form(...),
    priority: str = Form("Medium"),
    task_status: str = Form("Pending", alias="status"),
    due_date: str = Form(""),
    next_url: str = Form(""),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    redirect_to = auth.safe_next_url(next_url, fallback=f"/tasks/{task_id}")
    try:
        payload = TaskUpdate(
            title=title,
            description=description,
            employee_id=_parse_optional_int(employee_id),
            department=department,
            priority=priority,
            status=task_status,
            due_date=_parse_optional_date(due_date),
        )
        task = services.update_task(db, task_id, payload, actor="Web Dashboard")
        return _redirect(redirect_to, success=f"Task '{task.title}' updated.")
    except PydanticValidationError as exc:
        return _redirect(redirect_to, error=_format_pydantic_error(exc))
    except (services.ServiceError, ValueError) as exc:
        return _redirect(redirect_to, error=str(exc))


@router.post("/tasks/{task_id}/status")
def quick_status_action(
    task_id: int,
    task_status: str = Form(..., alias="status"),
    next_url: str = Form("/tasks"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    safe_next = auth.safe_next_url(next_url, fallback="/tasks")
    try:
        payload = TaskUpdate(status=task_status)
        task = services.update_task(db, task_id, payload, actor="Web Dashboard")
        return _redirect(safe_next, success=f"'{task.title}' marked as {task.status}.")
    except (PydanticValidationError, services.ServiceError, ValueError) as exc:
        msg = _format_pydantic_error(exc) if isinstance(exc, PydanticValidationError) else str(exc)
        return _redirect(safe_next, error=msg)


@router.post("/tasks/{task_id}/delete")
def delete_task_action(
    task_id: int,
    next_url: str = Form("/tasks"),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    safe_next = auth.safe_next_url(next_url, fallback="/tasks")
    try:
        result = services.delete_task(db, task_id, actor="Web Dashboard")
        return _redirect(safe_next, success=f"Deleted task '{result['title']}'.")
    except services.ServiceError as exc:
        return _redirect(safe_next, error=str(exc))


# ---------------------------------------------------------------------------
# Employees
# ---------------------------------------------------------------------------


@router.get("/employees", response_class=HTMLResponse)
def employees_page(
    request: Request,
    search: str | None = None,
    department: str | None = None,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    employees = services.list_employees(db, department=department, search=search)
    employee_cards = [
        {"employee": emp, "stats": services.compute_employee_task_counts(emp)}
        for emp in employees
    ]
    ctx = _base_context(request, "employees", "Employees", db)
    ctx.update(
        {
            "employee_cards": employee_cards,
            "filters": {"search": search or "", "department": department or ""},
        }
    )
    return templates.TemplateResponse(request, "employees.html", ctx)


@router.post("/employees/create")
def create_employee_action(
    name: str = Form(...),
    email: str = Form(...),
    department: str = Form(...),
    role: str = Form(""),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        payload = EmployeeCreate(name=name, email=email, department=department, role=role or None)
        emp = services.create_employee(db, payload, actor="Web Dashboard")
        return _redirect("/employees", success=f"Added employee '{emp.name}'.")
    except PydanticValidationError as exc:
        return _redirect("/employees", error=_format_pydantic_error(exc))
    except services.ServiceError as exc:
        return _redirect("/employees", error=str(exc))


@router.get("/employees/{employee_id}", response_class=HTMLResponse)
def employee_detail_page(
    employee_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    try:
        employee = services.get_employee(db, employee_id)
    except services.NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    ctx = _base_context(request, "employees", employee.name, db)
    ctx.update(
        {
            "employee": employee,
            "stats": services.compute_employee_task_counts(employee),
            "assigned_tasks": sorted(
                employee.tasks,
                key=lambda t: (t.status == "Completed", t.due_date or date.max, t.id),
            ),
        }
    )
    return templates.TemplateResponse(request, "employee_detail.html", ctx)


@router.post("/employees/{employee_id}/update")
def update_employee_action(
    employee_id: int,
    name: str = Form(...),
    email: str = Form(...),
    department: str = Form(...),
    role: str = Form(""),
    next_url: str = Form(""),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    redirect_to = auth.safe_next_url(next_url, fallback=f"/employees/{employee_id}")
    try:
        payload = EmployeeUpdate(name=name, email=email, department=department, role=role or None)
        emp = services.update_employee(db, employee_id, payload, actor="Web Dashboard")
        return _redirect(redirect_to, success=f"Updated employee '{emp.name}'.")
    except PydanticValidationError as exc:
        return _redirect(redirect_to, error=_format_pydantic_error(exc))
    except services.ServiceError as exc:
        return _redirect(redirect_to, error=str(exc))


@router.post("/employees/{employee_id}/delete")
def delete_employee_action(employee_id: int, db: Session = Depends(get_db)) -> RedirectResponse:
    try:
        result = services.delete_employee(db, employee_id, actor="Web Dashboard")
        return _redirect(
            "/employees",
            success=f"Removed '{result['name']}' ({result['unassigned_tasks']} task(s) unassigned).",
        )
    except services.ServiceError as exc:
        return _redirect("/employees", error=str(exc))


# ---------------------------------------------------------------------------
# Reports & Activity
# ---------------------------------------------------------------------------


@router.get("/reports", response_class=HTMLResponse)
def reports_page(request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    ctx = _base_context(request, "reports", "Reports & Analytics", db)
    ctx["report"] = services.get_reports_data(db)
    return templates.TemplateResponse(request, "reports.html", ctx)


@router.get("/activity", response_class=HTMLResponse)
def activity_page(
    request: Request,
    action: str | None = None,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    logs = services.list_activity_logs(db, action=action, limit=100)
    ctx = _base_context(request, "activity", "Activity Log", db)
    ctx.update(
        {
            "logs": logs,
            "action_filter": action or "",
            "action_options": [
                ("created", "Task Created"),
                ("updated", "Task Updated"),
                ("assigned", "Assignment Changed"),
                ("completed", "Task Completed"),
                ("deleted", "Task Deleted"),
                ("employee_created", "Employee Added"),
                ("employee_updated", "Employee Updated"),
                ("employee_deleted", "Employee Removed"),
            ],
        }
    )
    return templates.TemplateResponse(request, "activity.html", ctx)
