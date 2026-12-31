"""Real FastMCP server exposing TaskPilot operations over Streamable HTTP.

Zero AI API calls or models live here. External MCP clients (such as Claude)
connect to this server and invoke validated tools backed by the exact same
SQLAlchemy database and service layer as the web application.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastmcp import FastMCP
from pydantic import ValidationError as PydanticValidationError

from app import database, services
from app.schemas import TaskCreate, TaskUpdate

MCP_ACTOR = "MCP Client"

mcp = FastMCP(
    name="TaskPilot",
    instructions=(
        "TaskPilot team task management server. Use these tools to create, list, "
        "update, delete, and summarize team tasks stored in the TaskPilot database. "
        "All inputs are validated and changes are recorded in the Activity Log."
    ),
)


def _parse_iso_date(value: str | None, field_name: str = "due_date") -> date | None:
    if value is None or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(
            f"Invalid {field_name} '{value}'. Expected ISO format YYYY-MM-DD."
        ) from exc


def _format_validation_error(exc: PydanticValidationError) -> str:
    messages = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ()))
        msg = err.get("msg", "Invalid value")
        messages.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(messages)


@mcp.tool(
    name="create_task",
    description=(
        "Create a new task in TaskPilot. Accepts title, department, optional description, "
        "assignee (by employee_id or assignee_name/email), priority (Low, Medium, High, Urgent), "
        "status (Pending, In Progress, Completed), and due_date (YYYY-MM-DD)."
    ),
)
def create_task(
    title: str,
    department: str,
    description: str = "",
    employee_id: int | None = None,
    assignee_name: str | None = None,
    priority: str = "Medium",
    status: str = "Pending",
    due_date: str | None = None,
) -> dict[str, Any]:
    """Create a task in the shared TaskPilot database."""
    db = database.SessionLocal()
    try:
        parsed_due_date = _parse_iso_date(due_date)
        resolved_employee = services.find_employee_by_identifier(
            db, employee_id=employee_id, name_or_email=assignee_name
        )
        payload = TaskCreate(
            title=title,
            description=description,
            employee_id=resolved_employee.id if resolved_employee else None,
            department=department,
            priority=priority,
            status=status,
            due_date=parsed_due_date,
        )
        task = services.create_task(db, payload, actor=MCP_ACTOR)
        return {
            "success": True,
            "message": f"Task '{task.title}' created (ID {task.id}).",
            "task": services.serialize_task(task),
        }
    except PydanticValidationError as exc:
        return {"success": False, "error": _format_validation_error(exc)}
    except (services.ServiceError, ValueError) as exc:
        return {"success": False, "error": str(exc)}
    finally:
        db.close()


@mcp.tool(
    name="list_tasks",
    description=(
        "List tasks from TaskPilot with optional filtering by search query, status "
        "(Pending, In Progress, Completed, or Overdue), priority (Low, Medium, High, Urgent), "
        "department, employee_id, assignee_name, overdue_only flag, and result limit."
    ),
)
def list_tasks(
    search: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    department: str | None = None,
    employee_id: int | None = None,
    assignee_name: str | None = None,
    overdue_only: bool = False,
    limit: int = 50,
) -> dict[str, Any]:
    """List matching tasks with structured metadata."""
    db = database.SessionLocal()
    try:
        resolved_employee_id = employee_id
        if assignee_name and assignee_name.strip():
            emp = services.find_employee_by_identifier(
                db, employee_id=employee_id, name_or_email=assignee_name
            )
            resolved_employee_id = emp.id if emp else None

        clamped_limit = max(1, min(limit, 200))
        tasks = services.list_tasks(
            db,
            search=search,
            status=status,
            priority=priority,
            department=department,
            employee_id=resolved_employee_id,
            overdue_only=overdue_only,
            limit=clamped_limit,
        )
        return {
            "success": True,
            "count": len(tasks),
            "filters": {
                "search": search,
                "status": status,
                "priority": priority,
                "department": department,
                "employee_id": resolved_employee_id,
                "overdue_only": overdue_only,
                "limit": clamped_limit,
            },
            "tasks": [services.serialize_task(t) for t in tasks],
        }
    except (services.ServiceError, ValueError) as exc:
        return {"success": False, "error": str(exc)}
    finally:
        db.close()


@mcp.tool(
    name="update_task",
    description=(
        "Update an existing TaskPilot task by task_id. Provide only fields to change. "
        "Use clear_assignee=true to unassign or clear_due_date=true to remove a due date."
    ),
)
def update_task(
    task_id: int,
    title: str | None = None,
    description: str | None = None,
    department: str | None = None,
    employee_id: int | None = None,
    assignee_name: str | None = None,
    clear_assignee: bool = False,
    priority: str | None = None,
    status: str | None = None,
    due_date: str | None = None,
    clear_due_date: bool = False,
) -> dict[str, Any]:
    """Update a task and record changes in the Activity Log."""
    if task_id < 1:
        return {"success": False, "error": "task_id must be a positive integer."}

    db = database.SessionLocal()
    try:
        fields: dict[str, Any] = {}
        if title is not None:
            fields["title"] = title
        if description is not None:
            fields["description"] = description
        if department is not None:
            fields["department"] = department
        if priority is not None:
            fields["priority"] = priority
        if status is not None:
            fields["status"] = status

        if clear_assignee:
            fields["employee_id"] = None
        elif employee_id is not None or (assignee_name and assignee_name.strip()):
            emp = services.find_employee_by_identifier(
                db, employee_id=employee_id, name_or_email=assignee_name
            )
            fields["employee_id"] = emp.id if emp else None

        if clear_due_date:
            fields["due_date"] = None
        elif due_date is not None:
            fields["due_date"] = _parse_iso_date(due_date)

        if not fields:
            return {"success": False, "error": "No update fields were provided."}

        payload = TaskUpdate(**fields)
        task = services.update_task(db, task_id, payload, actor=MCP_ACTOR)
        return {
            "success": True,
            "message": f"Task {task.id} ('{task.title}') updated.",
            "task": services.serialize_task(task),
        }
    except PydanticValidationError as exc:
        return {"success": False, "error": _format_validation_error(exc)}
    except (services.ServiceError, ValueError) as exc:
        return {"success": False, "error": str(exc)}
    finally:
        db.close()


@mcp.tool(
    name="delete_task",
    description="Delete a task from TaskPilot by task_id. Historical activity logs are preserved.",
)
def delete_task(task_id: int) -> dict[str, Any]:
    """Delete a task from the shared TaskPilot database."""
    if task_id < 1:
        return {"success": False, "error": "task_id must be a positive integer."}

    db = database.SessionLocal()
    try:
        result = services.delete_task(db, task_id, actor=MCP_ACTOR)
        return {
            "success": True,
            "message": f"Deleted task '{result['title']}' (ID {task_id}).",
            **result,
        }
    except services.ServiceError as exc:
        return {"success": False, "error": str(exc)}
    finally:
        db.close()

@mcp.tool(
    name="get_activity_logs",
    description=(
        "Read TaskPilot activity history. Filter by task_id, action, or search "
        "term. This tool never modifies or deletes records."
    ),
)
def get_activity_logs(
    task_id: int | None = None,
    search: str | None = None,
    action: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Retrieve recent activity logs without modifying the database."""
    if task_id is not None and task_id < 1:
        return {"success": False, "error": "task_id must be positive."}

    clamped_limit = max(1, min(limit, 200))
    db = database.SessionLocal()

    try:
        logs = services.list_activity_logs(
            db,
            task_id=task_id,
            action=action,
            limit=200 if search and search.strip() else clamped_limit,
        )

        if search and search.strip():
            term = search.strip().casefold()
            logs = [
                log for log in logs
                if term in (log.task_title or "").casefold()
                or term in (log.details or "").casefold()
                or term in (log.actor or "").casefold()
                or term in (log.action or "").casefold()
            ]

        logs = logs[:clamped_limit]

        return {
            "success": True,
            "count": len(logs),
            "logs": [services.serialize_activity(log) for log in logs],
        }
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    finally:
        db.close()
@mcp.tool(
    name="get_task_summary",
    description=(
        "Get a comprehensive summary of TaskPilot tasks: total, pending, in-progress, "
        "completed, overdue count, completion percentage, priority and department breakdowns, "
        "upcoming deadlines, and overdue tasks."
    ),
)
def get_task_summary(upcoming_days: int = 7) -> dict[str, Any]:
    """Return live dashboard and workload metrics from the shared TaskPilot database."""
    db = database.SessionLocal()
    try:
        clamped_days = max(1, min(upcoming_days, 90))
        summary = services.get_task_summary(db, upcoming_days=clamped_days)
        employees = services.list_employees(db)
        return {
            "success": True,
            "upcoming_days": clamped_days,
            "total_employees": len(employees),
            "employees": [
                {"id": e.id, "name": e.name, "email": e.email, "department": e.department}
                for e in employees
            ],
            **summary,
        }
    except Exception as exc:
        return {"success": False, "error": str(exc)}
    finally:
        db.close()
