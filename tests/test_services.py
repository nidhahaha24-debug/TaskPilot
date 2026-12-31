"""Unit tests for TaskPilot business logic and SQLAlchemy models."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.orm import Session

from app import services
from app.schemas import EmployeeCreate, EmployeeUpdate, TaskCreate, TaskUpdate


def test_seed_demo_data_is_idempotent(test_db_session: Session) -> None:
    assert services.seed_demo_data(test_db_session) is True
    assert services.seed_demo_data(test_db_session) is False
    employees = services.list_employees(test_db_session)
    tasks = services.list_tasks(test_db_session)
    assert len(employees) == 6
    assert len(tasks) == 10


def test_employee_crud_and_unique_email(test_db_session: Session) -> None:
    emp = services.create_employee(
        test_db_session,
        EmployeeCreate(
            name="Nisha Rao",
            email="NISHA@COMPANY.COM",
            department="Engineering",
            role="Tech Lead",
        ),
    )
    assert emp.email == "nisha@company.com"

    with pytest.raises(services.ConflictError):
        services.create_employee(
            test_db_session,
            EmployeeCreate(
                name="Duplicate User",
                email="nisha@company.com",
                department="Product",
            ),
        )

    updated = services.update_employee(
        test_db_session,
        emp.id,
        EmployeeUpdate(department="Platform", role="Principal Engineer"),
    )
    assert updated.department == "Platform"
    assert updated.role == "Principal Engineer"

    task = services.create_task(
        test_db_session,
        TaskCreate(title="Architecture review", department="Platform", employee_id=emp.id),
    )
    assert task.employee_id == emp.id

    res = services.delete_employee(test_db_session, emp.id)
    assert res["deleted"] is True
    assert res["unassigned_tasks"] == 1

    refreshed_task = services.get_task(test_db_session, task.id)
    assert refreshed_task.employee_id is None


def test_task_lifecycle_overdue_and_activity_logs(test_db_session: Session) -> None:
    emp1 = services.create_employee(
        test_db_session,
        EmployeeCreate(name="Elena Kim", email="elena@example.com", department="Design"),
    )
    emp2 = services.create_employee(
        test_db_session,
        EmployeeCreate(name="Sam Patel", email="sam@example.com", department="Engineering"),
    )

    yesterday = date.today() - timedelta(days=1)
    task = services.create_task(
        test_db_session,
        TaskCreate(
            title="Ship mobile header",
            description="Fix responsive wrapping.",
            employee_id=emp1.id,
            department="Design",
            priority="high",
            status="pending",
            due_date=yesterday,
        ),
    )
    assert task.priority == "High"
    assert task.status == "Pending"
    assert task.is_overdue is True

    updated = services.update_task(
        test_db_session,
        task.id,
        TaskUpdate(employee_id=emp2.id, priority="Urgent", status="In Progress"),
    )
    assert updated.employee_id == emp2.id
    assert updated.priority == "Urgent"
    assert updated.status == "In Progress"
    assert updated.is_overdue is True

    completed = services.update_task(
        test_db_session,
        task.id,
        TaskUpdate(status="Completed"),
    )
    assert completed.status == "Completed"
    assert completed.completed_at is not None
    assert completed.is_overdue is False

    logs = services.list_activity_logs(test_db_session, task_id=task.id)
    actions = {log.action for log in logs}
    assert {"created", "assigned", "updated", "completed"}.issubset(actions)

    # Deleting task preserves activity logs with snapshot title
    del_result = services.delete_task(test_db_session, task.id)
    assert del_result["deleted"] is True
    all_logs = services.list_activity_logs(test_db_session, action="deleted")
    assert any(log.task_title == "Ship mobile header" and log.task_id is None for log in all_logs)


def test_reports_and_filters(seeded_db: Session) -> None:
    overdue = services.list_tasks(seeded_db, overdue_only=True)
    assert len(overdue) == 2

    eng_tasks = services.list_tasks(seeded_db, department="Engineering")
    assert len(eng_tasks) == 2

    reports = services.get_reports_data(seeded_db)
    assert reports["total_tasks"] == 10
    assert reports["completed_tasks"] == 3
    assert reports["overdue_tasks"] == 2
    assert reports["completion_percentage"] == 30.0
    assert len(reports["employee_distribution"]) == 6
    assert len(reports["by_department"]) == 5
