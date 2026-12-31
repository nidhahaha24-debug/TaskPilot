"""Integration tests for TaskPilot web pages and JSON REST API."""

from __future__ import annotations

from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import services


def test_web_pages_render_with_demo_data(client: TestClient, seeded_db: Session) -> None:
    for path, expected in [
        ("/", "Dashboard"),
        ("/tasks", "Finalize Q1 product roadmap"),
        ("/employees", "Aarav Mehta"),
        ("/reports", "Department Workload"),
        ("/activity", "Activity Timeline"),
    ]:
        response = client.get(path)
        assert response.status_code == 200, f"{path} returned {response.status_code}"
        assert expected in response.text


def test_web_form_task_and_employee_flows(client: TestClient) -> None:
    # Create employee via web form
    emp_res = client.post(
        "/employees/create",
        data={
            "name": "Maya Lin",
            "email": "maya.lin@example.com",
            "department": "Engineering",
            "role": "SRE",
        },
        follow_redirects=True,
    )
    assert emp_res.status_code == 200
    assert "Maya Lin" in emp_res.text

    # Create task via web form
    due = (date.today() + timedelta(days=3)).isoformat()
    task_res = client.post(
        "/tasks/create",
        data={
            "title": "Set up staging alerts",
            "description": "Configure PagerDuty webhook.",
            "department": "Engineering",
            "priority": "High",
            "status": "Pending",
            "due_date": due,
            "next_url": "/tasks",
        },
        follow_redirects=True,
    )
    assert task_res.status_code == 200
    assert "Set up staging alerts" in task_res.text


def test_rest_api_crud_cycle(client: TestClient) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    emp_res = client.post(
        "/api/employees",
        json={"name": "Alex Rivera", "email": "alex@example.com", "department": "Sales"},
    )
    assert emp_res.status_code == 201
    emp_id = emp_res.json()["id"]

    create_res = client.post(
        "/api/tasks",
        json={
            "title": "Follow up with Acme Corp",
            "department": "Sales",
            "employee_id": emp_id,
            "priority": "Urgent",
            "status": "Pending",
            "due_date": (date.today() - timedelta(days=2)).isoformat(),
        },
    )
    assert create_res.status_code == 201
    task = create_res.json()
    task_id = task["id"]
    assert task["is_overdue"] is True
    assert task["assignee_name"] == "Alex Rivera"

    patch_res = client.patch(f"/api/tasks/{task_id}", json={"status": "Completed"})
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "Completed"
    assert patch_res.json()["is_overdue"] is False

    summary_res = client.get("/api/summary")
    assert summary_res.status_code == 200
    assert summary_res.json()["completed_tasks"] == 1

    del_res = client.delete(f"/api/tasks/{task_id}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True

    missing_res = client.get(f"/api/tasks/{task_id}")
    assert missing_res.status_code == 404

    activity_res = client.get("/api/activity")
    assert activity_res.status_code == 200
    assert len(activity_res.json()) >= 3


def test_empty_database_renders_gracefully(client: TestClient) -> None:
    for path in ("/", "/tasks", "/employees", "/reports", "/activity"):
        res = client.get(path)
        assert res.status_code == 200
