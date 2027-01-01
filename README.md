# TaskPilot

### Work organized. Teams accountable. Deadlines under control.

TaskPilot is a team task-management application designed to help teams organize tasks, manage employee responsibilities, monitor deadlines, and track work progress through a centralized dashboard.

It also integrates with **Claude Desktop through the Model Context Protocol (MCP)**, allowing users to manage and retrieve task information conversationally.

**Live Application:** https://taskpilot-3wwr.onrender.com  
**GitHub Repository:** https://github.com/nidhahaha24-debug/TaskPilot

---

## 🎥 Project Demo

Watch the complete TaskPilot walkthrough, including its features, functionality, and implementation.

[![TaskPilot Project Demo](https://img.youtube.com/vi/m1y0T58oQhE/maxresdefault.jpg)](https://youtu.be/m1y0T58oQhE)

▶️ **[Watch TaskPilot Demo on YouTube](https://youtu.be/m1y0T58oQhE)**

## 1. Project Overview

TaskPilot addresses common team-management challenges such as scattered task information, limited visibility into progress, unclear responsibilities, and difficulty tracking deadlines.

The application combines a traditional task-management dashboard with an external AI assistant integration.

**Core principle: Zero AI inside TaskPilot.**

TaskPilot does not use embedded AI models or AI API calls. Claude handles conversational reasoning, while TaskPilot manages application logic, business data, and task operations.

## 2. Key Features

- **Dashboard:** Overview of total, pending, in-progress, completed, and overdue tasks.
- **Task Management:** Create, view, update, delete, assign, and track tasks.
- **Employee Management:** Organize employees, departments, and task assignments.
- **Reports:** View task distribution, department workload, priorities, and completion progress.
- **Activity History:** Maintain timestamped records of task-related activities.
- **REST API:** Access application functionality through structured API endpoints.
- **Claude MCP Integration:** Interact with TaskPilot using external MCP-compatible clients.

## 3. Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| Database ORM | SQLAlchemy |
| Database | SQLite (local), PostgreSQL (production) |
| Frontend | HTML, CSS, JavaScript, Jinja2 |
| AI Integration | Model Context Protocol |
| MCP Framework | FastMCP |
| Deployment | Render |
| Testing | Pytest |

## 4. System Architecture

The application follows a layered architecture:

1. Users interact with the TaskPilot web dashboard.
2. The frontend communicates with the FastAPI backend.
3. The backend uses SQLAlchemy to manage database operations.
4. PostgreSQL stores persistent application data in production.
5. Claude Desktop connects to TaskPilot through the FastMCP server.
6. MCP tools expose selected task-management operations to Claude.

Claude provides conversational intelligence. TaskPilot remains responsible for validating and executing application operations.

## 5. MCP Integration – Available Tools

TaskPilot exposes six MCP tools:

| MCP Tool | Function |
|---|---|
| `create_task` | Create a new task |
| `list_tasks` | Retrieve and filter tasks |
| `update_task` | Modify existing task details |
| `delete_task` | Delete a task |
| `get_task_summary` | Retrieve task statistics and summaries |
| `get_activity_logs` | Retrieve recorded task activity history |

These tools allow Claude Desktop to interact with TaskPilot using structured requests rather than manually navigating the dashboard.

## 6. Project Structure

```text
TaskPilot/
├── app/
│   ├── main.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── services.py
│   ├── auth.py
│   ├── mcp/
│   │   └── server.py
│   ├── routes/
│   │   ├── web.py
│   │   └── api.py
│   ├── templates/
│   └── static/
├── tests/
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

## 7. Run Locally

### Prerequisites

- Python 3.10 or later
- Git
- pip

### Installation

Clone the repository:

```bash
git clone https://github.com/nidhahaha24-debug/TaskPilot.git
cd TaskPilot
```

Create and activate a virtual environment:

**Windows PowerShell:**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure environment variables using `.env.example` as a reference. For local development, use the documented development defaults. Never commit actual credentials.

Start the application:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open the application:

- Dashboard: http://127.0.0.1:8000/
- Tasks: http://127.0.0.1:8000/tasks
- Employees: http://127.0.0.1:8000/employees
- Reports: http://127.0.0.1:8000/reports
- Activity History: http://127.0.0.1:8000/activity
- API Documentation: http://127.0.0.1:8000/docs
- MCP Endpoint: http://127.0.0.1:8000/mcp

## 8. Claude Desktop Integration

TaskPilot exposes its MCP server through the `/mcp` endpoint using Streamable HTTP.

Claude Desktop can connect through an MCP-compatible transport such as `mcp-remote`.

For authenticated remote deployments, configure the MCP client with the endpoint and the required Bearer token.

**Important:** Never publish access tokens, passwords, session secrets, or private configuration files in the repository.

## 9. Authentication and Security

The application supports configurable authentication.

Production deployment uses authentication and protected access to the dashboard and MCP endpoint. Local development can use the documented development configuration.

Sensitive values are supplied through environment variables and should not be committed to source control.

## 10. Testing

The project includes automated tests for application services, web routes, API functionality, and MCP integration.

Run the test suite:

```bash
python -m pytest -v
```

## 11. Deployment

TaskPilot is deployed using Render.

**Live Application:** https://taskpilot-3wwr.onrender.com

The production deployment uses PostgreSQL for persistent data storage and environment-based configuration.

## 12. Current MVP Scope and Future Improvements

Potential future improvements include:

- Multi-tenant workspaces and role-based access.
- Email and Slack deadline notifications.
- Recurring task schedules.
- Database schema migrations using Alembic.
- Expanded reporting and analytics.
- Additional MCP-powered workflows.

## 13. Project Demonstration

Explore the live application and source code:

- **Live Demo:** https://taskpilot-3wwr.onrender.com
- **Source Code:** https://github.com/nidhahaha24-debug/TaskPilot

---

### Developed as a Product & Technology Project

**TaskPilot — Work organized. Teams accountable. Deadlines under control.**
