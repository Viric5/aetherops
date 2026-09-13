# AetherOps

Autonomous business operations workflows with explicit multi-agent decisions, human approval gates, and an optional LLM explanation layer.

A small AI Business Operations platform demonstrating multi-agent business workflows.

## What it does

Create an order for a product. The system:

1. Sales Agent validates the order.
2. Inventory Agent checks stock.
3. If there is a shortage, Procurement Agent evaluates suppliers.
4. Risk Agent scores suppliers.
5. Finance Agent checks the budget.
6. Manager Agent chooses a supplier or requests human approval.
7. The workflow stores every agent event and its final decision.

The MVP works without an LLM. The agent layer has explicit `Agent`, `Tool`, `AgentContext`, permissions and state contracts. An Ollama/OpenAI-compatible provider can be enabled for explanations without handing deterministic business decisions to the model.

## Run in VS Code

### Windows PowerShell

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs

For PostgreSQL, run `docker compose up --build`. Local development defaults to SQLite; set `DATABASE_URL` to a `postgresql+asyncpg://...` URL to use PostgreSQL outside Compose.

### Linux/macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

## Quick demo

Create an order:

```bash
curl -X POST http://127.0.0.1:8000/orders \
  -H "Content-Type: application/json" \
  -d '{"customer_id":1,"items":[{"product_id":1,"quantity":500}]}'
```

Then inspect the workflow:

```text
GET /workflows/{workflow_id}
GET /workflows/{workflow_id}/events
GET /agents
GET /agents/{name}/status
```

Approve or reject a pending purchase:

```text
POST /approvals/{approval_id}/approve
POST /approvals/{approval_id}/reject
```

## Demo data

Product 1 starts with stock 180. The default order of 500 therefore triggers procurement.
Suppliers and budget are seeded automatically on startup.

## Architecture

- FastAPI REST API
- SQLAlchemy async persistence
- SQLite for zero-config local development
- Small in-house agent framework with tools, permissions and explicit workflow state
- Optional LLM adapter boundary
- Human approval endpoint for expensive purchases

PostgreSQL/RabbitMQ can be introduced after the MVP once the domain flow is stable.

## Optional LLM explanations

The Compose setup can use the OpenRouter free model `nvidia/nemotron-3.5-lightning:free` for supplier-risk explanations. The deterministic risk score, supplier choice and approval decision remain in Python.

Copy `.env.example` to `.env`, set `LLM_ENABLED=true`, and add a newly generated OpenRouter key. Never commit `.env` or paste a real key into source files:

```powershell
Copy-Item .env.example .env
# Edit .env and set OPENROUTER_API_KEY plus LLM_ENABLED=true
docker compose up --build -d
```

LLM results are recorded as `RISK_EXPLAINED` and `AGENT_SUMMARY` workflow events. Each agent produces a short decision summary for the dashboard. If OpenRouter is unavailable, the workflow continues with deterministic decisions and the dashboard labels the fallback as `DETERMINISTIC`.

To enable LLM summaries in Compose, set both variables in `.env`:

```text
LLM_ENABLED=true
OPENROUTER_API_KEY=your-key
```

The business decisions remain deterministic: the LLM only explains the decisions and cannot change scores, supplier selection or approval policy.

## Security

All secrets belong in environment variables. If a key is ever exposed, revoke it at the provider immediately and create a replacement before continuing. The repository ignores `.env`, local databases, virtual environments, and Python cache files.
