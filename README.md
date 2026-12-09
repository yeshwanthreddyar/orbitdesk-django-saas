# OrbitDesk · Multi-tenant business management

OrbitDesk is a standalone Django application for managing clients, invoices, teams and financial snapshots across separate business workspaces. It includes a server-rendered dashboard with original animated isometric artwork, a browsable Django REST Framework API, and Celery reporting. The default Docker stack uses PostgreSQL and Redis. The local SQLite option is convenient for exploring the project without Docker.

## What you can do

- Register or sign in from dedicated pages, then create a workspace or join one with an owner's help.
- Switch between businesses. Each workspace has separate memberships, customers, invoices, and snapshots.
- Add and edit customer accounts and invoices. Track draft, sent, and paid invoices, record due dates, and see totals in INR.
- As a workspace owner, give existing accounts Editor or Viewer access and remove that access.
- Generate a snapshot of customer counts and invoice counts and totals by status. In Docker, a separate Celery worker processes the task and writes the report back to PostgreSQL.
- Read and manage workspace records through the browsable API. Membership is checked separately for every workspace.
- Use the dashboard on mobile or desktop. The original SVG artwork and floating layers respect the operating system's reduced-motion setting.

| Action | Owner | Editor | Viewer |
| --- | --- | --- | --- |
| View workspace records and reports | Yes | Yes | Yes |
| Add or edit customers and invoices | Yes | Yes | No |
| Generate snapshots | Yes | Yes | No |
| Delete records and manage membership | Yes | No | No |

## Run on Windows without Docker

From the extracted project folder, open PowerShell (Python 3.12 recommended):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_demo
.\.venv\Scripts\python.exe manage.py runserver
```

The seed command asks you to choose a password for the demo users. Open **http://127.0.0.1:8000/** and sign in as:

- `demo-owner`: owns Northstar Studio and Blueprint Supply.
- `demo-editor`: can create and edit Northstar records.
- `demo-viewer`: can read Northstar, but cannot change it.

Use the password you chose. Existing demo accounts are not reset on repeated seeding. To skip demo data, omit the seed command and visit **http://127.0.0.1:8000/register/** to create an account and a fresh workspace. For Linux or macOS, replace the Windows Python path with `./.venv/bin/python`; use `python3.12 -m venv .venv` to create the environment.

Local mode uses SQLite and runs Celery tasks synchronously. No Redis service is required. If you want logins to persist across local server restarts, set a private `DJANGO_SECRET_KEY` environment variable before starting the server. Otherwise Django generates a temporary development key.

## Run PostgreSQL + Redis + Celery

Install Docker Desktop and start its engine. In the project directory:

1. Copy `.env.example` to `.env` and put locally generated secret values next to `POSTGRES_PASSWORD` and `DJANGO_SECRET_KEY`. Do not commit this file. You can generate a suitable random value with `python -c "import secrets; print(secrets.token_hex(32))"`.
2. Run the following commands:

```sh
docker compose up --build -d
docker compose exec web python manage.py seed_demo
docker compose logs -f web worker
```

The first web startup applies migrations. Open the same localhost URL, enter a demo workspace, and select **Generate report**. In this mode a report can display **Queued**; refresh to see **Ready** after the worker processes it. The PostgreSQL volume preserves data when you run `docker compose down`.

## REST API

Authenticate through the web login, then open the API links in a workspace dashboard for DRF's browsable UI. JSON clients can use the session cookie and must send a valid CSRF token on unsafe methods.

| Path | Methods |
| --- | --- |
| `/api/<workspace>/customers/` | GET, POST |
| `/api/<workspace>/customers/<id>/` | GET, PUT, PATCH, DELETE |
| `/api/<workspace>/invoices/` | GET, POST |
| `/api/<workspace>/invoices/<id>/` | GET, PUT, PATCH, DELETE |
| `/api/<workspace>/snapshots/` | GET |
| `/api/<workspace>/snapshots/<id>/` | GET |
| `/api/<workspace>/snapshots/generate/` | POST |

A workspace is resolved from the signed-in user's membership; the slug alone grants nothing. HTML and API CRUD constrain records to that workspace, and an invoice can only select that workspace's customer. Duplicate customer emails and invoice references are prevented within a workspace. Unrelated users receive 404 rather than seeing the workspace.

## Test the project

```sh
python manage.py check
python manage.py test
python manage.py makemigrations --check --dry-run
```

Run with the virtual environment's Python, or prepend `docker compose exec web`. Tests cover registration, role gates, workspace isolation, form and API validation, CSRF, pagination and report aggregates. The starter configuration is intended for local development, not publicly exposed use. It does not charge customers, send invoices by email, or implement subscription billing. Tenant isolation here is application-level, not PostgreSQL row-level security.

`orbit/` holds configuration and routing; `workspaces/` holds models, permissions, API, reports and tests; `templates/` and `static/` contain the interface. No databases, passwords, or third-party artwork are bundled.

## Admin and audit logs

Run `python manage.py migrate`, then open `/admin/` on this project's address.
For a fresh database, use `python manage.py createsuperuser` and enter a unique
password at the hidden prompt.

- **Audit logs > Request and sign-in events** shows route patterns, response
  statuses, sign-ins, sign-outs, and failed sign-ins. Actor IDs match user IDs.
- **Administration > Log entries** shows changes made through Django Admin.
- Both views are read-only and restricted to superusers. The audit table does
  not store passwords, raw URLs, query parameters, form data, or uploads.
  Static files, routine admin reads, historical logs, and external service logs
  are not collected. Manage the audit table's retention with your database.

Open `/admin/logs/` for the separate, searchable audit dashboard. It combines
app requests, authentication events, and Django Admin changes in a single
timeline. Sign in with the same active Django superuser account.
