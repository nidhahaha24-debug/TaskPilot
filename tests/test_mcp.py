"""End-to-end tests for TaskPilot's FastMCP server and tools."""

from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta
from typing import Any

from fastmcp import Client
from sqlalchemy.orm import Session

from app import services
from app.mcp.server import mcp
from app.schemas import EmployeeCreate


def _extract_payload(result: Any) -> dict[str, Any]:
    """Extract dict payload from FastMCP 4 CallToolResult across representations."""
    if hasattr(result, "structured_content") and isinstance(result.structured_content, dict):
        data = result.structured_content
        if "result" in data and isinstance(data["result"], dict):
            return data["result"]
        return data
    if hasattr(result, "data") and isinstance(result.data, dict):
        return result.data
    content = getattr(result, "content", [])
    for block in content:
        text = getattr(block, "text", None)
        if text:
            return json.loads(text)
    raise AssertionError(f"Could not extract JSON payload from MCP result: {result!r}")


def test_mcp_exposes_all_required_tools(test_db_session: Session) -> None:
    async def _run() -> set[str]:
        async with Client(mcp) as client:
            tools = await client.list_tools()
            return {tool.name for tool in tools}

    tool_names = asyncio.run(_run())
    assert {
        "create_task",
        "list_tasks",
        "update_task",
        "delete_task",
        "get_task_summary",
    }.issubset(tool_names)


def test_mcp_tools_full_workflow_and_validation(test_db_session: Session) -> None:
    services.create_employee(
        test_db_session,
        EmployeeCreate(name="Priya Sharma", email="priya@example.com", department="Product"),
    )

    async def _run() -> None:
        async with Client(mcp) as client:
            # 1. Invalid priority rejected cleanly
            bad_res = _extract_payload(
                await client.call_tool(
                    "create_task",
                    {
                        "title": "Bad priority task",
                        "department": "Product",
                        "priority": "Extreme",
                    },
                )
            )
            assert bad_res["success"] is False
            assert "priority" in bad_res["error"].lower()

            # 2. Invalid date rejected cleanly
            bad_date = _extract_payload(
                await client.call_tool(
                    "create_task",
                    {
                        "title": "Bad date task",
                        "department": "Product",
                        "due_date": "31-12-2026",
                    },
                )
            )
            assert bad_date["success"] is False
            assert "YYYY-MM-DD" in bad_date["error"]

            # 3. Create overdue task assigned by name
            past_due = (date.today() - timedelta(days=3)).isoformat()
            created = _extract_payload(
                await client.call_tool(
                    "create_task",
                    {
                        "title": "Draft Q2 OKRs",
                        "description": "Align department leads on targets.",
                        "department": "Product",
                        "assignee_name": "Priya Sharma",
                        "priority": "Urgent",
                        "due_date": past_due,
                    },
                )
            )
            assert created["success"] is True
            task_id = created["task"]["id"]
            assert created["task"]["assignee_name"] == "Priya Sharma"
            assert created["task"]["is_overdue"] is True

            # 4. List overdue tasks
            listed = _extract_payload(
                await client.call_tool("list_tasks", {"overdue_only": True})
            )
            assert listed["success"] is True
            assert listed["count"] == 1
            assert listed["tasks"][0]["id"] == task_id

            # 5. Update status to Completed
            updated = _extract_payload(
                await client.call_tool(
                    "update_task",
                    {"task_id": task_id, "status": "Completed", "priority": "High"},
                )
            )
            assert updated["success"] is True
            assert updated["task"]["status"] == "Completed"
            assert updated["task"]["priority"] == "High"
            assert updated["task"]["is_overdue"] is False

            # 6. Read activity logs for the created task
            activity = _extract_payload(
                await client.call_tool(
                    "get_activity_logs",
                    {"task_id": task_id, "limit": 20},
                )
            )
            assert activity["success"] is True
            assert activity["count"] >= 2
            assert any(
                log["task_title"] == "Draft Q2 OKRs"
                for log in activity["logs"]
            )

            # 7. Summary reflects exact shared DB state
            summary = _extract_payload(await client.call_tool("get_task_summary", {}))
            assert summary["success"] is True
            assert summary["total_tasks"] == 1
            assert summary["completed_tasks"] == 1
            assert summary["overdue_tasks"] == 0
            assert summary["completion_percentage"] == 100.0
            assert summary["total_employees"] == 1

            # 7. Delete task
            deleted = _extract_payload(
                await client.call_tool("delete_task", {"task_id": task_id})
            )
            assert deleted["success"] is True
            assert deleted["deleted"] is True

            # 8. Deleting missing task returns structured error
            missing = _extract_payload(
                await client.call_tool("delete_task", {"task_id": task_id})
            )
            assert missing["success"] is False

    asyncio.run(_run())

    # Confirm MCP actor was logged in the shared database
    logs = services.list_activity_logs(test_db_session)
    assert any(log.actor == "MCP Client" for log in logs)
