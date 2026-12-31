# TaskPilot

**Work organized. Teams accountable. Deadlines under control.**

TaskPilot is a B2B SaaS MVP for team task management. Managers can track employees, tasks, deadlines, department workloads, and audit logs through a polished web dashboard — or manage tasks using natural language through an external MCP client (such as Claude) connected over **Streamable HTTP**.

> **Zero AI Inside TaskPilot:** TaskPilot contains **no AI API calls, no AI API keys, and no embedded AI models**. It strictly stores, validates, retrieves, updates, and displays team data. External MCP clients connect to `/mcp` to invoke structured tools.

---

## Features

- **Dashboard:** Total, pending, in-progress, completed, and overdue task counts, completion percentage bar, upcoming deadlines (14 days), and recent activity feed.
- **Task Management:** Full CRUD, title & description, employee assignment, department selection, priority (`Low`, `Medium`, `High`, `Urgent`), status (`Pending`, `In Progress`, `Completed`), due dates, automatic overdue detection, search & multi-facet filtering, inline quick status switching.
- **Employee Management:** Add, edit, and delete employees (name, unique email, department, optional role) with per-employee task summaries and assigned task lists. Deleting an employee cleanly unassigns their tasks without losing history.
- **Reports:** Employee-wise task distribution, department workload stacked bars, priority breakdown, overall completion percentage, and overdue task counts.
- **Activity Log:** Timestamped audit trail recording task creation, updates (field-level diffs), assignment changes, completions, deletions, and employee changes — clearly distinguishing `Web Dashboard`, `REST API`, `MCP Client`, and `System Seed`.
- **MCP Server (FastMCP / Streamable HTTP):** Real tools mounted at `/mcp` sharing the exact same SQLAlchemy database and service layer:
  - `create_task`
  - `list_tasks`
  - `update_task`
  - `delete_task`
  - `get_task_summary`
- **Database Ready for PostgreSQL:** Configured via `DATABASE_URL` environment variable (SQLite locally by default, PostgreSQL supported out of the box).

---

## Project Structure

```text
TaskPilot/
├── app/
│   ├── main.py              # FastAPI app + mounted FastMCP /mcp endpoint
│   ├── database.py          # Env-based SQLAlchemy engine & session setup
│   ├── models.py            # Employee, Task, ActivityLog ORM models
│   ├── schemas.py           # Pydantic validation schemas
│   ├── services.py          # Shared business logic & idempotent demo seeder
│   ├── mcp/
│   │   ├── __init__.py
│   │   └── server.py        # FastMCP tools over Streamable HTTP
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── web.py           # Jinja2 HTML pages & form handlers
│   │   └── api.py           # JSON REST API (/api/*)
│   ├── templates/           # Responsive SaaS Jinja2 templates
│   └── static/              # Local CSS & JS (no external CDN required)
├── tests/                   # Automated service, web, API, and MCP tests
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Quick Start (Local Development)

Using the existing virtual environment on Windows PowerShell:

```powershell
# 1. Install dependencies (already installed in this workspace's venv)
.\venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. (Optional) Copy environment config
Copy-Item .env.example .env

# 3. Run TaskPilot (FastAPI + FastMCP)
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### URLs

- **Web Dashboard:** http://127.0.0.1:8000/
- **Tasks:** http://127.0.0.1:8000/tasks
- **Employees:** http://127.0.0.1:8000/employees
- **Reports:** http://127.0.0.1:8000/reports
- **Activity Log:** http://127.0.0.1:8000/activity
- **API Docs (Swagger):** http://127.0.0.1:8000/docs
- **MCP Endpoint (Streamable HTTP):** http://127.0.0.1:8000/mcp

Demo employees and tasks are seeded automatically on first startup when the database is empty. Set `SEED_DEMO_DATA=false` in `.env` to start with a blank database.

---

## Authentication & Production Security

For local development, `AUTH_ENABLED` defaults to `false` so you can run TaskPilot immediately with no login required.

For public or staging deployments, set `AUTH_ENABLED=true` (when `APP_ENV=production`, TaskPilot **fails closed** at startup if auth is disabled or required secrets are missing/too short):

```powershell
# 1. Generate a password hash (recommended over plaintext ADMIN_PASSWORD)
.\venv\Scripts\python.exe -c "from app.auth import hash_password; print(hash_password('replace-with-strong-password'))"

# 2. Generate SESSION_SECRET and MCP_API_TOKEN (run twice)
.\venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Configure in `.env` (see `.env.example`):

```env
APP_ENV=production
AUTH_ENABLED=true
ADMIN_USERNAME=admin
ADMIN_PASSWORD_HASH=scrypt$...
SESSION_SECRET=<random-secret-at-least-32-chars>
MCP_API_TOKEN=<random-token-at-least-24-chars>
SESSION_COOKIE_SECURE=true
```

What is protected when `AUTH_ENABLED=true`:
- **Web dashboard & form actions:** Protected by signed `HttpOnly`, `SameSite=Lax` session cookies (`/login`, `/logout`), safe local `next` redirect validation, and same-origin `Origin`/`Referer` CSRF checks on `POST`.
- **REST API (`/api/*`):** `GET /api/health` stays public for health checks; all other endpoints require `Authorization: Bearer <API_TOKEN or MCP_API_TOKEN>` or a valid logged-in session cookie.
- **Swagger/OpenAPI docs:** Disabled automatically when `APP_ENV=production`.
- **MCP endpoint (`/mcp`):** Protected by FastMCP's `TokenVerifier` (`Authorization: Bearer <MCP_API_TOKEN>` using constant-time comparison).
- **HTTP security headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: same-origin` are applied to every response.

### Connecting Claude / MCP Clients

**Local unauthenticated dev (`AUTH_ENABLED=false`):**

```bash
claude mcp add --transport http taskpilot http://127.0.0.1:8000/mcp
```

**Authenticated / remote deployment (`AUTH_ENABLED=true`):**

```bash
claude mcp add --transport http taskpilot https://your-domain.com/mcp --header "Authorization: Bearer YOUR_MCP_API_TOKEN"
```

### Claude Desktop (via `mcp-remote` bridge)

For `claude_desktop_config.json`, bridge with `mcp-remote` (requires Node.js):

```json
{
  "mcpServers": {
    "taskpilot": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://127.0.0.1:8000/mcp",
        "--header",
        "Authorization: Bearer YOUR_MCP_API_TOKEN"
      ]
    }
  }
}
```

> **Note for Claude.ai web Connectors:** Bearer-token authentication works directly with Claude Code CLI, `mcp-remote`, MCP Inspector, and HTTP clients that send custom headers. Custom web connectors requiring full OAuth 2.1 + Dynamic Client Registration are not included in this minimal layer.

### Available MCP Tools

| Tool | Purpose |
| --- | --- |
| `create_task` | Create a task with title, department, optional description, assignee (`employee_id` or `assignee_name`/email), priority, status, and due date (`YYYY-MM-DD`). |
| `list_tasks` | List/filter tasks by search text, status (`Pending`, `In Progress`, `Completed`, `Overdue`), priority, department, employee, `overdue_only`, and limit. |
| `update_task` | Update any subset of fields on a task by `task_id` (plus `clear_assignee` / `clear_due_date` flags). |
| `delete_task` | Delete a task by `task_id` while preserving historical activity logs. |
| `get_task_summary` | Return counts, completion %, overdue list, upcoming deadlines, priority/department breakdowns, and employee directory. |

---

## PostgreSQL Configuration

To switch from SQLite to PostgreSQL later, install a driver (e.g. `psycopg[binary]`) and set:

```env
DATABASE_URL=postgresql+psycopg://username:password@localhost:5432/taskpilot
```

No code changes are required.

---

## Running Tests

```powershell
.\venv\Scripts\python.exe -m pytest -v
```

---

## Current MVP Limitations

- No user login/authentication or multi-tenant workspace isolation yet (single-team MVP intended for local or trusted internal use; add auth & HTTPS before exposing publicly on the internet).
- No email/Slack deadline notifications or recurring task schedules.
- Database schema creation uses `SQLAlchemy.create_all()`; production PostgreSQL deployments with evolving schemas should adopt Alembic migrations.
- MCP `/mcp` endpoint is unauthenticated in local MVP mode (protect with auth/API token before public hosting).
