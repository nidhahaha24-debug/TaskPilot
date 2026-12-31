"""Shared business logic for TaskPilot.

Both the FastAPI web/REST routes and the FastMCP server tools call these
functions so validation, overdue detection, reporting, and activity logging
stay completely consistent across every interface.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.models import (
    DEPARTMENT_VALUES,
    PRIORITY_VALUES,
    STATUS_VALUES,
    ActivityLog,
    Employee,
    Task,
    utc_now,
)
from app.schemas import EmployeeCreate, EmployeeUpdate, TaskCreate, TaskUpdate


class ServiceError(Exception):
    """Base domain error raised by service operations."""


class NotFoundError(ServiceError):
    """Raised when a requested record does not exist."""


class ConflictError(ServiceError):
    """Raised when a uniqueness or integrity constraint is violated."""


class ValidationError(ServiceError):
    """Raised when business-rule validation fails."""


# ---------------------------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------------------------


def serialize_employee(employee: Employee, task_counts: dict[str, int] | None = None) -> dict[str, Any]:
    """Convert an Employee ORM instance to a JSON-serializable dictionary."""
    data: dict[str, Any] = {
        "id": employee.id,
        "name": employee.name,
        "email": employee.email,
        "department": employee.department,
        "role": employee.role,
        "created_at": employee.created_at.isoformat(),
        "updated_at": employee.updated_at.isoformat(),
    }
    if task_counts is not None:
        data.update(task_counts)
    return data


def serialize_task(task: Task) -> dict[str, Any]:
    """Convert a Task ORM instance to a JSON-serializable dictionary."""
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "employee_id": task.employee_id,
        "assignee_name": task.assignee.name if task.assignee else None,
        "assignee_email": task.assignee.email if task.assignee else None,
        "department": task.department,
        "priority": task.priority,
        "status": task.status,
        "due_date": task.due_date.isoformat() if task.due_date else None,
        "is_overdue": task.is_overdue,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
    }


def serialize_activity(log: ActivityLog) -> dict[str, Any]:
    """Convert an ActivityLog ORM instance to a JSON-serializable dictionary."""
    return {
        "id": log.id,
        "task_id": log.task_id,
        "task_title": log.task_title,
        "action": log.action,
        "actor": log.actor,
        "details": log.details,
        "created_at": log.created_at.isoformat(),
    }


def _record_activity(
    db: Session,
    *,
    task_id: int | None,
    task_title: str,
    action: str,
    actor: str,
    details: str,
) -> ActivityLog:
    log = ActivityLog(
        task_id=task_id,
        task_title=task_title[:200],
        action=action,
        actor=actor,
        details=details,
        created_at=utc_now(),
    )
    db.add(log)
    return log


# ---------------------------------------------------------------------------
# Employee operations
# ---------------------------------------------------------------------------


def list_employees(db: Session, department: str | None = None, search: str | None = None) -> list[Employee]:
    """Return employees ordered by name with optional department and search filters."""
    stmt = select(Employee).options(joinedload(Employee.tasks))
    if department and department.strip():
        stmt = stmt.where(func.lower(Employee.department) == department.strip().lower())
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Employee.name.ilike(term),
                Employee.email.ilike(term),
                Employee.department.ilike(term),
                Employee.role.ilike(term),
            )
        )
    stmt = stmt.order_by(Employee.name.asc())
    return list(db.scalars(stmt).unique().all())


def get_employee(db: Session, employee_id: int) -> Employee:
    """Fetch a single employee with assigned tasks or raise NotFoundError."""
    stmt = (
        select(Employee)
        .options(joinedload(Employee.tasks))
        .where(Employee.id == employee_id)
    )
    employee = db.scalars(stmt).unique().first()
    if employee is None:
        raise NotFoundError(f"Employee with ID {employee_id} not found.")
    return employee


def find_employee_by_identifier(
    db: Session,
    *,
    employee_id: int | None = None,
    name_or_email: str | None = None,
) -> Employee | None:
    """Resolve an employee by ID, email, or exact/unique partial name."""
    if employee_id is not None:
        emp = db.get(Employee, employee_id)
        if emp is None:
            raise NotFoundError(f"Employee with ID {employee_id} not found.")
        if name_or_email and name_or_email.strip():
            needle = name_or_email.strip().lower()
            if needle not in (emp.name.lower(), emp.email.lower()):
                raise ValidationError(
                    f"employee_id {employee_id} ({emp.name}) does not match assignee '{name_or_email}'."
                )
        return emp

    if name_or_email and name_or_email.strip():
        needle = name_or_email.strip().lower()
        exact = db.scalars(
            select(Employee).where(
                or_(func.lower(Employee.email) == needle, func.lower(Employee.name) == needle)
            )
        ).first()
        if exact is not None:
            return exact

        matches = list(
            db.scalars(
                select(Employee).where(Employee.name.ilike(f"%{name_or_email.strip()}%"))
            ).all()
        )
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            names = ", ".join(f"{m.name} (ID {m.id})" for m in matches)
            raise ValidationError(
                f"Multiple employees match '{name_or_email}': {names}. Please specify employee_id."
            )
        raise NotFoundError(f"No employee found matching '{name_or_email}'.")

    return None


def create_employee(db: Session, data: EmployeeCreate, actor: str = "Web Dashboard") -> Employee:
    """Create a new employee ensuring unique email."""
    existing = db.scalars(
        select(Employee).where(func.lower(Employee.email) == data.email.lower())
    ).first()
    if existing is not None:
        raise ConflictError(f"An employee with email '{data.email}' already exists.")

    employee = Employee(
        name=data.name,
        email=data.email,
        department=data.department,
        role=data.role,
    )
    db.add(employee)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError(f"An employee with email '{data.email}' already exists.") from exc

    _record_activity(
        db,
        task_id=None,
        task_title=employee.name,
        action="employee_created",
        actor=actor,
        details=f"Added employee {employee.name} ({employee.email}) to {employee.department}.",
    )
    db.commit()
    db.refresh(employee)
    return employee


def update_employee(
    db: Session,
    employee_id: int,
    data: EmployeeUpdate,
    actor: str = "Web Dashboard",
) -> Employee:
    """Update an existing employee."""
    employee = get_employee(db, employee_id)
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return employee

    if "email" in updates and updates["email"] is not None:
        existing = db.scalars(
            select(Employee).where(
                func.lower(Employee.email) == updates["email"].lower(),
                Employee.id != employee_id,
            )
        ).first()
        if existing is not None:
            raise ConflictError(f"Another employee already uses email '{updates['email']}'.")

    changes: list[str] = []
    for field in ("name", "email", "department", "role"):
        if field in updates:
            old_val = getattr(employee, field)
            new_val = updates[field]
            if old_val != new_val:
                setattr(employee, field, new_val)
                label = field.replace("_", " ").capitalize()
                changes.append(f"{label}: {old_val or 'None'} → {new_val or 'None'}")

    if changes:
        employee.updated_at = utc_now()
        _record_activity(
            db,
            task_id=None,
            task_title=employee.name,
            action="employee_updated",
            actor=actor,
            details="; ".join(changes),
        )
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError("Email address must be unique.") from exc
        db.refresh(employee)
    return employee


def delete_employee(db: Session, employee_id: int, actor: str = "Web Dashboard") -> dict[str, Any]:
    """Delete an employee and unassign their tasks while keeping task history intact."""
    employee = get_employee(db, employee_id)
    name = employee.name
    email = employee.email
    unassigned_count = len(employee.tasks)

    for task in employee.tasks:
        task.employee_id = None
        task.updated_at = utc_now()
        _record_activity(
            db,
            task_id=task.id,
            task_title=task.title,
            action="assigned",
            actor=actor,
            details=f"Unassigned from {name} because employee record was removed.",
        )

    _record_activity(
        db,
        task_id=None,
        task_title=name,
        action="employee_deleted",
        actor=actor,
        details=f"Removed employee {name} ({email}). {unassigned_count} task(s) unassigned.",
    )
    db.delete(employee)
    db.commit()
    return {
        "deleted": True,
        "employee_id": employee_id,
        "name": name,
        "unassigned_tasks": unassigned_count,
    }


def compute_employee_task_counts(employee: Employee) -> dict[str, Any]:
    """Compute summary counts for a single employee's loaded tasks."""
    today = date.today()
    total = len(employee.tasks)
    pending = sum(1 for t in employee.tasks if t.status == "Pending")
    in_progress = sum(1 for t in employee.tasks if t.status == "In Progress")
    completed = sum(1 for t in employee.tasks if t.status == "Completed")
    overdue = sum(
        1 for t in employee.tasks if t.status != "Completed" and t.due_date is not None and t.due_date < today
    )
    completion_rate = round((completed / total) * 100, 1) if total > 0 else 0.0
    return {
        "total": total,
        "pending": pending,
        "in_progress": in_progress,
        "completed": completed,
        "overdue": overdue,
        "completion_rate": completion_rate,
    }


# ---------------------------------------------------------------------------
# Task operations
# ---------------------------------------------------------------------------


def list_tasks(
    db: Session,
    *,
    search: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    department: str | None = None,
    employee_id: int | None = None,
    overdue_only: bool = False,
    limit: int | None = None,
) -> list[Task]:
    """List tasks matching optional filters, sorted by urgency and due date."""
    stmt = select(Task).options(joinedload(Task.assignee))

    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.outerjoin(Employee, Task.employee_id == Employee.id).where(
            or_(
                Task.title.ilike(term),
                Task.description.ilike(term),
                Task.department.ilike(term),
                Employee.name.ilike(term),
            )
        )

    if status and status.strip():
        normalized = status.strip().lower().replace("_", " ").replace("-", " ")
        normalized = " ".join(normalized.split())
        if normalized == "overdue":
            overdue_only = True
        else:
            stmt = stmt.where(func.lower(Task.status) == normalized)

    if priority and priority.strip():
        stmt = stmt.where(func.lower(Task.priority) == priority.strip().lower())

    if department and department.strip():
        stmt = stmt.where(func.lower(Task.department) == department.strip().lower())

    if employee_id is not None:
        stmt = stmt.where(Task.employee_id == employee_id)

    if overdue_only:
        stmt = stmt.where(
            Task.status != "Completed",
            Task.due_date.is_not(None),
            Task.due_date < date.today(),
        )

    stmt = stmt.order_by(Task.created_at.desc(), Task.id.desc())
    if limit is not None and limit > 0:
        stmt = stmt.limit(limit)

    return list(db.scalars(stmt).unique().all())


def get_task(db: Session, task_id: int) -> Task:
    """Fetch a single task with its assignee or raise NotFoundError."""
    stmt = select(Task).options(joinedload(Task.assignee)).where(Task.id == task_id)
    task = db.scalars(stmt).unique().first()
    if task is None:
        raise NotFoundError(f"Task with ID {task_id} not found.")
    return task


def create_task(db: Session, data: TaskCreate, actor: str = "Web Dashboard") -> Task:
    """Create a task, validate assignee if specified, and record activity log."""
    assignee: Employee | None = None
    if data.employee_id is not None:
        assignee = db.get(Employee, data.employee_id)
        if assignee is None:
            raise NotFoundError(f"Employee with ID {data.employee_id} not found.")

    completed_at = utc_now() if data.status == "Completed" else None
    task = Task(
        title=data.title,
        description=data.description,
        employee_id=assignee.id if assignee else None,
        department=data.department,
        priority=data.priority,
        status=data.status,
        due_date=data.due_date,
        completed_at=completed_at,
    )
    db.add(task)
    db.flush()

    detail_parts = [
        f"Created in {task.department}",
        f"Priority: {task.priority}",
        f"Status: {task.status}",
    ]
    if assignee:
        detail_parts.append(f"Assigned to {assignee.name}")
    if task.due_date:
        detail_parts.append(f"Due {task.due_date.isoformat()}")

    _record_activity(
        db,
        task_id=task.id,
        task_title=task.title,
        action="created",
        actor=actor,
        details=" | ".join(detail_parts),
    )

    if assignee:
        _record_activity(
            db,
            task_id=task.id,
            task_title=task.title,
            action="assigned",
            actor=actor,
            details=f"Assigned to {assignee.name} ({assignee.department}).",
        )

    db.commit()
    return get_task(db, task.id)


def update_task(
    db: Session,
    task_id: int,
    data: TaskUpdate,
    actor: str = "Web Dashboard",
) -> Task:
    """Update a task and log field changes, reassignments, and completions."""
    task = get_task(db, task_id)
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return task

    general_changes: list[str] = []
    assignment_change: str | None = None
    completed_now = False
    reopened_now = False

    if "title" in updates and updates["title"] is not None and updates["title"] != task.title:
        general_changes.append(f"Title: '{task.title}' → '{updates['title']}'")
        task.title = updates["title"]

    if (
        "description" in updates
        and updates["description"] is not None
        and updates["description"] != task.description
    ):
        task.description = updates["description"]
        general_changes.append("Description updated")

    if (
        "department" in updates
        and updates["department"] is not None
        and updates["department"] != task.department
    ):
        general_changes.append(f"Department: {task.department} → {updates['department']}")
        task.department = updates["department"]

    if (
        "priority" in updates
        and updates["priority"] is not None
        and updates["priority"] != task.priority
    ):
        general_changes.append(f"Priority: {task.priority} → {updates['priority']}")
        task.priority = updates["priority"]

    if "due_date" in updates and updates["due_date"] != task.due_date:
        old_due = task.due_date.isoformat() if task.due_date else "None"
        new_due = updates["due_date"].isoformat() if updates["due_date"] else "None"
        general_changes.append(f"Due date: {old_due} → {new_due}")
        task.due_date = updates["due_date"]

    if "employee_id" in updates:
        new_emp_id = updates["employee_id"]
        if new_emp_id != task.employee_id:
            old_name = task.assignee.name if task.assignee else "Unassigned"
            if new_emp_id is None:
                task.employee_id = None
                assignment_change = f"Unassigned from {old_name}."
            else:
                new_emp = db.get(Employee, new_emp_id)
                if new_emp is None:
                    raise NotFoundError(f"Employee with ID {new_emp_id} not found.")
                task.employee_id = new_emp.id
                assignment_change = f"Reassigned from {old_name} to {new_emp.name}."

    if "status" in updates and updates["status"] is not None and updates["status"] != task.status:
        old_status = task.status
        new_status = updates["status"]
        task.status = new_status
        if new_status == "Completed":
            task.completed_at = utc_now()
            completed_now = True
        elif old_status == "Completed":
            task.completed_at = None
            reopened_now = True
        general_changes.append(f"Status: {old_status} → {new_status}")

    has_changes = bool(general_changes or assignment_change or completed_now)
    if has_changes:
        task.updated_at = utc_now()

        if general_changes:
            _record_activity(
                db,
                task_id=task.id,
                task_title=task.title,
                action="updated",
                actor=actor,
                details="; ".join(general_changes),
            )

        if assignment_change:
            _record_activity(
                db,
                task_id=task.id,
                task_title=task.title,
                action="assigned",
                actor=actor,
                details=assignment_change,
            )

        if completed_now:
            _record_activity(
                db,
                task_id=task.id,
                task_title=task.title,
                action="completed",
                actor=actor,
                details=f"Marked '{task.title}' as Completed.",
            )
        elif reopened_now:
            _record_activity(
                db,
                task_id=task.id,
                task_title=task.title,
                action="updated",
                actor=actor,
                details=f"Reopened task to status '{task.status}'.",
            )

        db.commit()

    return get_task(db, task.id)


def delete_task(db: Session, task_id: int, actor: str = "Web Dashboard") -> dict[str, Any]:
    """Delete a task while preserving historical activity log entries."""
    task = get_task(db, task_id)
    title = task.title
    department = task.department

    # Detach existing logs explicitly for consistent behavior across DB engines.
    existing_logs = list(db.scalars(select(ActivityLog).where(ActivityLog.task_id == task_id)).all())
    for log in existing_logs:
        log.task_id = None

    _record_activity(
        db,
        task_id=None,
        task_title=title,
        action="deleted",
        actor=actor,
        details=f"Deleted task '{title}' (ID {task_id}) from {department}.",
    )
    db.delete(task)
    db.commit()
    return {"deleted": True, "task_id": task_id, "title": title}


# ---------------------------------------------------------------------------
# Activity logs, dashboard & reports
# ---------------------------------------------------------------------------


def list_activity_logs(
    db: Session,
    *,
    action: str | None = None,
    task_id: int | None = None,
    limit: int = 50,
) -> list[ActivityLog]:
    """Return recent activity logs ordered newest first."""
    stmt = select(ActivityLog)
    if action and action.strip():
        stmt = stmt.where(ActivityLog.action == action.strip().lower())
    if task_id is not None:
        stmt = stmt.where(ActivityLog.task_id == task_id)
    stmt = stmt.order_by(ActivityLog.created_at.desc(), ActivityLog.id.desc()).limit(limit)
    return list(db.scalars(stmt).all())


def get_task_summary(db: Session, *, upcoming_days: int = 7) -> dict[str, Any]:
    """Return aggregate task metrics, deadlines, overdue count, and department breakdown."""
    tasks = list(db.scalars(select(Task).options(joinedload(Task.assignee))).unique().all())
    today = date.today()
    window_end = today + timedelta(days=upcoming_days)

    total = len(tasks)
    pending = sum(1 for t in tasks if t.status == "Pending")
    in_progress = sum(1 for t in tasks if t.status == "In Progress")
    completed = sum(1 for t in tasks if t.status == "Completed")
    overdue_tasks = [
        t for t in tasks if t.status != "Completed" and t.due_date is not None and t.due_date < today
    ]
    upcoming_tasks = [
        t
        for t in tasks
        if t.status != "Completed"
        and t.due_date is not None
        and today <= t.due_date <= window_end
    ]
    upcoming_tasks.sort(key=lambda t: (t.due_date or date.max, t.id))
    overdue_tasks.sort(key=lambda t: (t.due_date or date.min, t.id))

    completion_percentage = round((completed / total) * 100, 1) if total > 0 else 0.0

    by_priority = {p: sum(1 for t in tasks if t.priority == p) for p in PRIORITY_VALUES}
    dept_counts: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "pending": 0, "in_progress": 0, "completed": 0, "overdue": 0}
    )
    for t in tasks:
        bucket = dept_counts[t.department]
        bucket["total"] += 1
        if t.status == "Pending":
            bucket["pending"] += 1
        elif t.status == "In Progress":
            bucket["in_progress"] += 1
        elif t.status == "Completed":
            bucket["completed"] += 1
        if t.is_overdue:
            bucket["overdue"] += 1

    return {
        "total_tasks": total,
        "pending_tasks": pending,
        "in_progress_tasks": in_progress,
        "completed_tasks": completed,
        "overdue_tasks": len(overdue_tasks),
        "completion_percentage": completion_percentage,
        "by_priority": by_priority,
        "by_department": [
            {
                "department": dept,
                **counts,
                "completion_rate": round((counts["completed"] / counts["total"]) * 100, 1)
                if counts["total"] > 0
                else 0.0,
            }
            for dept, counts in sorted(dept_counts.items(), key=lambda item: (-item[1]["total"], item[0]))
        ],
        "upcoming_deadlines": [serialize_task(t) for t in upcoming_tasks],
        "overdue_list": [serialize_task(t) for t in overdue_tasks],
    }


def get_dashboard_data(db: Session) -> dict[str, Any]:
    """Assemble all metrics and lists needed by the main dashboard."""
    summary = get_task_summary(db, upcoming_days=14)
    total_employees = db.scalar(select(func.count(Employee.id))) or 0
    recent_activity = list_activity_logs(db, limit=10)
    return {
        **summary,
        "total_employees": total_employees,
        "recent_activity": recent_activity,
    }


def get_reports_data(db: Session) -> dict[str, Any]:
    """Assemble employee-wise distribution and department workload analytics."""
    summary = get_task_summary(db, upcoming_days=14)
    employees = list_employees(db)
    tasks = list_tasks(db)

    employee_distribution: list[dict[str, Any]] = []
    for emp in employees:
        counts = compute_employee_task_counts(emp)
        employee_distribution.append(
            {
                "id": emp.id,
                "name": emp.name,
                "email": emp.email,
                "department": emp.department,
                "role": emp.role or "Team Member",
                **counts,
            }
        )
    employee_distribution.sort(key=lambda item: (-item["total"], item["name"]))

    unassigned_tasks = [t for t in tasks if t.employee_id is None]
    unassigned_counts = {
        "total": len(unassigned_tasks),
        "pending": sum(1 for t in unassigned_tasks if t.status == "Pending"),
        "in_progress": sum(1 for t in unassigned_tasks if t.status == "In Progress"),
        "completed": sum(1 for t in unassigned_tasks if t.status == "Completed"),
        "overdue": sum(1 for t in unassigned_tasks if t.is_overdue),
    }

    return {
        **summary,
        "total_employees": len(employees),
        "employee_distribution": employee_distribution,
        "unassigned_counts": unassigned_counts,
        "priority_breakdown": [
            {
                "priority": p,
                "count": summary["by_priority"].get(p, 0),
                "share": round((summary["by_priority"].get(p, 0) / summary["total_tasks"]) * 100, 1)
                if summary["total_tasks"] > 0
                else 0.0,
            }
            for p in PRIORITY_VALUES
        ],
    }


def get_department_options(db: Session) -> list[str]:
    """Return standard departments merged with any custom departments in the DB."""
    emp_depts = set(db.scalars(select(Employee.department).distinct()).all())
    task_depts = set(db.scalars(select(Task.department).distinct()).all())
    ordered = list(DEPARTMENT_VALUES)
    for dept in sorted(emp_depts | task_depts):
        if dept and dept not in ordered:
            ordered.append(dept)
    return ordered


def get_filter_options(db: Session) -> dict[str, Any]:
    """Return selectable dropdown options for templates and forms."""
    return {
        "departments": get_department_options(db),
        "priorities": list(PRIORITY_VALUES),
        "statuses": list(STATUS_VALUES),
    }


# ---------------------------------------------------------------------------
# Demo data seeding (idempotent)
# ---------------------------------------------------------------------------


def seed_demo_data(db: Session) -> bool:
    """Populate realistic sample employees, tasks, and logs if DB is empty.

    Returns True if demo data was inserted, False if records already existed.
    """
    existing_employees = db.scalar(select(func.count(Employee.id))) or 0
    existing_tasks = db.scalar(select(func.count(Task.id))) or 0
    if existing_employees > 0 or existing_tasks > 0:
        return False

    today = date.today()
    now = utc_now()

    demo_employees = [
        ("Aarav Mehta", "aarav.mehta@taskpilot.local", "Engineering", "Backend Engineer"),
        ("Priya Sharma", "priya.sharma@taskpilot.local", "Product", "Product Manager"),
        ("Rohan Verma", "rohan.verma@taskpilot.local", "Design", "Senior UI/UX Designer"),
        ("Maya Nair", "maya.nair@taskpilot.local", "Marketing", "Growth Lead"),
        ("Daniel Brooks", "daniel.brooks@taskpilot.local", "Operations", "Operations Manager"),
        ("Sofia Patel", "sofia.patel@taskpilot.local", "Engineering", "QA Engineer"),
    ]

    emp_map: dict[str, Employee] = {}
    for name, email, department, role in demo_employees:
        emp = Employee(name=name, email=email, department=department, role=role)
        db.add(emp)
        db.flush()
        emp_map[name] = emp

    demo_tasks = [
        {
            "title": "Finalize Q1 product roadmap",
            "description": "Consolidate customer discovery notes and lock key milestones with engineering leads.",
            "assignee": "Priya Sharma",
            "department": "Product",
            "priority": "Urgent",
            "status": "In Progress",
            "due_date": today - timedelta(days=2),
        },
        {
            "title": "Migrate billing webhooks to v2 schema",
            "description": "Update payload validation, retry queue handling, and staging smoke tests.",
            "assignee": "Aarav Mehta",
            "department": "Engineering",
            "priority": "High",
            "status": "In Progress",
            "due_date": today + timedelta(days=2),
        },
        {
            "title": "Redesign onboarding checklist modal",
            "description": "Streamline first-run workspace setup from 5 steps to 3 clear prompts.",
            "assignee": "Rohan Verma",
            "department": "Design",
            "priority": "Medium",
            "status": "Completed",
            "due_date": today - timedelta(days=4),
        },
        {
            "title": "Audit vendor SLA renewals",
            "description": "Review cloud hosting and analytics contracts expiring next quarter.",
            "assignee": "Daniel Brooks",
            "department": "Operations",
            "priority": "High",
            "status": "Pending",
            "due_date": today - timedelta(days=1),
        },
        {
            "title": "Publish enterprise security overview PDF",
            "description": "Prepare a two-page brief covering encryption, backups, and access controls.",
            "assignee": "Maya Nair",
            "department": "Marketing",
            "priority": "Medium",
            "status": "In Progress",
            "due_date": today + timedelta(days=5),
        },
        {
            "title": "Run regression suite for role permissions",
            "description": "Verify manager vs member permissions across tasks, reports, and exports.",
            "assignee": "Sofia Patel",
            "department": "Engineering",
            "priority": "High",
            "status": "Pending",
            "due_date": today + timedelta(days=1),
        },
        {
            "title": "Prepare launch announcement email sequence",
            "description": "Draft 3-part nurture sequence highlighting MCP workflow automation.",
            "assignee": "Maya Nair",
            "department": "Marketing",
            "priority": "Low",
            "status": "Pending",
            "due_date": today + timedelta(days=9),
        },
        {
            "title": "Document database backup runbook",
            "description": "Write clear recovery steps for SQLite local snapshots and PostgreSQL pg_dump.",
            "assignee": "Daniel Brooks",
            "department": "Operations",
            "priority": "Medium",
            "status": "Completed",
            "due_date": today - timedelta(days=6),
        },
        {
            "title": "Build design tokens for dark status pills",
            "description": "Ensure WCAG AA contrast ratios across Priority and Status badges.",
            "assignee": "Rohan Verma",
            "department": "Design",
            "priority": "Low",
            "status": "Pending",
            "due_date": today + timedelta(days=11),
        },
        {
            "title": "Triage customer feedback from beta cohort",
            "description": "Tag recurring UX requests and assign top 5 items to sprint backlog.",
            "assignee": "Priya Sharma",
            "department": "Product",
            "priority": "High",
            "status": "Completed",
            "due_date": today - timedelta(days=3),
        },
    ]

    for idx, item in enumerate(demo_tasks):
        assignee = emp_map[item["assignee"]]
        created_ts = now - timedelta(hours=(len(demo_tasks) - idx) * 6)
        completed_ts = created_ts + timedelta(hours=18) if item["status"] == "Completed" else None
        task = Task(
            title=item["title"],
            description=item["description"],
            employee_id=assignee.id,
            department=item["department"],
            priority=item["priority"],
            status=item["status"],
            due_date=item["due_date"],
            completed_at=completed_ts,
            created_at=created_ts,
            updated_at=completed_ts or created_ts,
        )
        db.add(task)
        db.flush()

        db.add(
            ActivityLog(
                task_id=task.id,
                task_title=task.title,
                action="created",
                actor="System Seed",
                details=f"Created in {task.department} | Priority: {task.priority} | Assigned to {assignee.name}",
                created_at=created_ts,
            )
        )
        if item["status"] == "Completed":
            db.add(
                ActivityLog(
                    task_id=task.id,
                    task_title=task.title,
                    action="completed",
                    actor="System Seed",
                    details=f"Marked '{task.title}' as Completed.",
                    created_at=completed_ts,
                )
            )
        elif item["status"] == "In Progress":
            db.add(
                ActivityLog(
                    task_id=task.id,
                    task_title=task.title,
                    action="updated",
                    actor="System Seed",
                    details="Status: Pending → In Progress",
                    created_at=created_ts + timedelta(hours=3),
                )
            )

    db.commit()
    return True
