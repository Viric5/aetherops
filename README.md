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

The workflow works without an LLM. The agent layer has explicit `Agent`, `Tool`, `AgentContext`, permissions and state contracts. OpenRouter with the free Gemma 4 model is the default optional explanation provider; supplier scoring, selection, and approval decisions remain deterministic and are never handed to the model.

The Russian Shopping Assistant at `/ui/shopper.html` compares your catalog products against a buyer's request, quantity, budget, and current stock. Recommendations are deterministic; an optional model explains the ranked options but cannot change them or place an order. Selected products enter the supplier, risk, finance, and human-approval workflow.

New workspaces start empty: no fictional companies, products, or suppliers are created. Import products from a public catalog or add them manually; company selection is not required. Warehouse stock and supplier offers are separate facts that you enter yourself.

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

To enable OpenRouter locally, create an API key in your OpenRouter account and set it in the current PowerShell session before starting the app:

```powershell
$env:LLM_ENABLED = "true"
$env:LLM_API_KEY = "your-openrouter-key"
uvicorn app.main:app --reload
```

The default model is `google/gemma-4-26b-a4b-it:free`. Free model availability and rate limits are controlled by OpenRouter and may change. Never commit or share the API key. When enabled, relevant buyer requests, product and supplier data are sent to OpenRouter for explanations; keep sensitive information out of those fields if that is not acceptable. The model cannot change prices, stock, scores, supplier selection, or approval decisions.

### Linux/macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

## Public deployment on free tiers

The included `render.yaml` deploys the website and FastAPI API together as one Docker service. Create a free PostgreSQL database with a provider such as Neon, then deploy this repository as a Render Blueprint and set `DATABASE_URL` to the provider's PostgreSQL connection URL. The app converts common PostgreSQL URLs to its asyncpg driver and TLS options. Render generates `SESSION_SECRET` for the service. Production startup rejects SQLite and weak/default session secrets so guest workspaces do not silently depend on an ephemeral container filesystem.

The free web service may sleep when idle and take longer to answer its first request after waking. Free-tier limits and availability can change; this setup has no uptime guarantee. Keep database credentials and any optional model key in the hosting provider's secret settings, never in the repository. The model is disabled by default; all agent workflows remain available using deterministic rules without a model key.

## Guest sessions and API

The browser creates a private guest workspace automatically. Catalog stock, orders, workflows, and approvals are isolated per workspace. Guest workspaces are tied to the browser's signed, HttpOnly cookie rather than an account, so clearing the cookie or switching browsers creates a separate workspace; cookies expire after 90 days.

API clients should call `POST /auth/guest` once, retain the `aetherops_session` cookie from `Set-Cookie`, and send it with subsequent requests. The same signed value can be sent as `Authorization: Bearer <cookie-value>`. For example:

```bash
curl -c aetherops.cookies -X POST https://YOUR_HOST/auth/guest
curl -b aetherops.cookies https://YOUR_HOST/products
```

The API documentation is available at `/docs` on the deployed host.

## Add your data

The UI creates a private workspace automatically. On `/ui/` or `/ui/shopper.html`, import a public HTTPS catalog page or add products manually. Imports read only embedded Schema.org `Product`/`ItemList` data with EUR prices; the page must be accessible without login and must not redirect. Imported availability is not treated as your warehouse stock: enter your own stock quantity, or leave it at zero. Add suppliers linked to each product when you want the agents to evaluate coverage, supplier risk, and procurement cost. Orders no longer require a company record.

API clients can import products after calling `POST /auth/guest`:

```bash
curl -b aetherops.cookies -X POST http://127.0.0.1:8000/products/import \
  -H "Content-Type: application/json" \
  -d '{"url":"https://YOUR_PUBLIC_CATALOG_URL","initial_stock":0}'
```

Or create products and suppliers manually:

```bash
curl -c aetherops.cookies -X POST http://127.0.0.1:8000/auth/guest
curl -b aetherops.cookies -X POST http://127.0.0.1:8000/products \
  -H "Content-Type: application/json" -d '{"name":"Your product","price":120,"stock":180}'
curl -b aetherops.cookies -X POST http://127.0.0.1:8000/suppliers \
  -H "Content-Type: application/json" \
  -d '{"product_id":PRODUCT_ID,"name":"Your supplier","unit_price":8.5,"risk":"LOW","available_qty":1000}'
```

Then submit an order using the IDs returned by the API; send the cookie on all follow-up requests:

```bash
curl -b aetherops.cookies -X POST http://127.0.0.1:8000/orders \
  -H "Content-Type: application/json" \
  -d '{"items":[{"product_id":PRODUCT_ID,"quantity":500}]}'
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

## Architecture

- FastAPI REST API
- SQLAlchemy async persistence
- SQLite for zero-config local development
- Small in-house agent framework with tools, permissions and explicit workflow state
- Optional LLM adapter boundary
- Human approval endpoint for expensive purchases

PostgreSQL/RabbitMQ can be introduced after the MVP once the domain flow is stable.

## Optional LLM explanations

The Compose setup can use the OpenRouter free model `google/gemma-4-26b-a4b-it:free` for agent summaries, supplier-risk explanations, and shopping recommendations. The deterministic risk score, supplier choice and approval decision remain in Python.

Copy `.env.example` to `.env`, set `LLM_ENABLED=true`, and add an OpenRouter key created in your account. Compose reads `.env`; for local PowerShell development, set the environment variables in the current session as shown above. Never commit `.env` or paste a real key into source files:

```powershell
Copy-Item .env.example .env
# Edit .env and set LLM_API_KEY plus LLM_ENABLED=true
docker compose up --build -d
```

LLM results are recorded as `RISK_EXPLAINED` and `AGENT_SUMMARY` workflow events. Each agent produces a short Russian decision summary for the dashboard. If OpenRouter is unavailable or no key is configured, the workflow continues with deterministic decisions and the dashboard labels the fallback as `ПРАВИЛА`.

To enable LLM summaries in Compose, set both variables in `.env`:

```text
LLM_ENABLED=true
LLM_API_KEY=your-key
```

The business decisions remain deterministic: the LLM only explains the decisions and cannot change scores, supplier selection or approval policy.

## Security

All secrets belong in environment variables. If a key is ever exposed, revoke it at the provider immediately and create a replacement before continuing. The repository ignores `.env`, local databases, virtual environments, and Python cache files.
