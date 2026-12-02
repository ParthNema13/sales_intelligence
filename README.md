# Sales Intelligence: prospect to draft

A rep names a target. The system researches the company, finds the most relevant real signal, and writes a draft
that refers to it. The draft is checked automatically and a human reviews it before anything leaves. **Nothing is ever sent.**

```
Company profile -> Add prospect -> Enrich (free) -> Research (general / 6-agent detailed) -> Pick hook -> Draft -> Checks -> Review -> Approve -> Copy
```

## Quick start

Needs Python 3.11+ and a MongoDB (local Community Server installed as a service, or a free Atlas cluster).

```powershell
# Windows PowerShell                       # macOS / Linux
python -m venv .venv                       # python3 -m venv .venv && source .venv/bin/activate
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000 and register. All configuration is in `.env` (already created, with a generated secret).

### Connect Grok (the AI part)
In `.env`: `LLM_PROVIDER=grok`, `LLM_API_KEY=<your xAI key>`, `LLM_MODEL=<a model your xAI account lists>`, then restart.
Grok is called through xAI's OpenAI-compatible endpoint (`https://api.x.ai/v1`). `anthropic` and `openai` also work.
Without a model, everything still runs but drafts are template-based and say so.

### Free data sources
- **Enrichment** needs no key: the company's own website (meta description) and Wikipedia (only when the article clearly matches the name).
- **Detailed research** (`SEARCH_PROVIDER` in `.env`): blank = reads only the prospect's own website; `tavily` + `SEARCH_API_KEY` = live news,
  hiring and web search (Tavily has a free tier); `simulated` = clearly-labelled FICTIONAL data for trying the app.

### Try the whole flow with no key (offline demo)
```
python scripts/mock_llm_server.py            # terminal 2: fixed, schema-valid answers; NOT a real AI
# .env: LLM_PROVIDER=grok  LLM_BASE_URL=http://127.0.0.1:8765  LLM_API_KEY=x  LLM_MODEL=mock  SEARCH_PROVIDER=simulated
```
1. **Company Information** -> upload `sample_company_profile.docx` -> review -> Save. (Or fill the form by hand.)
2. **Customers** -> Add customer. To see rich research on fictional data run
   `python scripts/seed_sample_data.py --email you@example.com` (overwrites your company profile with a sample one and adds 4 sample prospects).
3. Open a prospect -> **Run Detailed Research** (or General).
4. **Generate Outreach** -> pick the prospect, target role, tone -> Generate -> edit -> Approve -> Copy.

With a real Grok key, steps 3-4 use the real model, and real company websites/Wikipedia/Tavily for the data.

## What makes the draft trustworthy (the part to look at)

- **The hook is chosen from real signals only.** The model must cite a signal id from the research; an id that does not exist is discarded.
  Signals carry their source, date and confidence. Calculated fit scores are never used as a hook.
- **The model may only name products and features you configured**, and phrase uncertain signals with hedging.
- **Eight automatic checks** run on every draft and again after every edit. *Blockers* (links, placeholders, statistics not found in the
  research or your configuration) refuse approval. *Warnings* (length, subject, hook not referenced, missing hedge, product not named) are shown.
- **Extra instructions can change style, never facts.** The rep's text and all research text are fenced as data in the prompt.
- **Your document upload is grounded too:** product and plan names must appear in the document, and prices must appear in its text.
- No send endpoint exists. Approve means "reviewed"; you copy the text into your own email or LinkedIn.

## What was verified, and what was not

Verified here (174 automated tests + driving the real pages against a live server): auth and workspace isolation, company form and DOCX/PDF
extraction, customer CRUD, enrichment logic (mocked HTTP), general and 6-agent research, the outreach pipeline end to end including blocked
and fixed drafts, the Grok client protocol (local server), SSRF-safe fetching (including IP pinning over real TLS).

**Not verified, because the build sandbox had no internet and no keys:** a live call to Grok, Tavily, Wikipedia or a real prospect website;
a real browser (pages were exercised in a DOM simulator). Model output quality depends on the model you choose. Please run one real prospect
through it and read the draft critically.

## Known limits
One admin per workspace; no password reset or login rate limiting; research runs in-process (a restart fails running jobs); enrichment cannot
supply industry or headcount from free sources, so those are entered by hand; hiring data is partial; scanned PDFs are not supported (no OCR).

## Tests
`pip install -r requirements-dev.txt` then `pytest` (needs MongoDB at `mongodb://localhost:27017`, override with `TEST_MONGODB_URI`; engine tests need nothing).

---

# Build notes by phase

AI-powered B2B sales intelligence platform.

**Phase 1:** project setup, MongoDB, authentication
(JWT in HttpOnly cookies, CSRF protection, Argon2), workspace isolation, dashboard shell.

**Phase 3 (this version):** detailed multi-agent research (see the Phase 3 section at the end).

**Phase 2:** General Research engine: explainable fit score, product matching,
subscription recommendation and structured reports. Company configuration and customer management are
**not built yet**, so Phase 2 is tested with clearly-labelled fictional sample data (see below).

## Run it

Prerequisites: Python 3.11+ and a running MongoDB.

MongoDB options (pick one):
- Local install (recommended): install MongoDB Community Server from https://www.mongodb.com/try/download/community
  (on Windows, choose "Run as a Service" in the installer). Default `MONGODB_URI=mongodb://localhost:27017` works as is.
- MongoDB Atlas (free tier): put your connection string in `MONGODB_URI` in `.env`

**Windows (PowerShell)**
```powershell
cd sales-intelligence
python -m venv .venv
.\.venv\Scripts\Activate.ps1      # if blocked: Set-ExecutionPolicy -Scope Process Bypass
pip install -r requirements.txt
uvicorn app.main:app --reload
```

**macOS / Linux**
```bash
cd sales-intelligence
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Configuration lives in `.env` (a ready-to-use development file is included; `.env.example` is the
template). To make a new secret: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

Open http://127.0.0.1:8000 — API docs (development only) at http://127.0.0.1:8000/api/docs.

## Verify

1. `http://127.0.0.1:8000/api/health` returns `{"status":"ok"}` (confirms MongoDB connection).
2. Visit `/dashboard` while signed out: you are redirected to `/login`.
3. Register at `/register`: you land on the dashboard with your name and company in the header.
   Every count is 0 and each panel shows an empty state.
4. Refresh the page: you stay signed in.
5. Click each sidebar item. Company, Customers, Research Reports and Generate Outreach show
   "Not available yet"; Settings shows your account details.
6. Logout, then press Back: you are sent to `/login`. Logging in with a wrong password shows an error.
7. Duplicate email: registering the same email again shows "An account with this email already exists".
8. In browser dev tools, Application → Cookies: `access_token` is **HttpOnly**; `csrf_token` is not.
9. Mongo check (`mongosh`): `use sales_intelligence; db.users.find(); db.companies.find(); db.users.getIndexes()`.
10. Tests: `pip install pytest httpx` then `pytest` (no MongoDB needed).

## Design decisions

- **Same-origin frontend + API.** FastAPI serves the static files, so cookies just work and CORS is not needed.
- **Auth in one dependency** (`app/auth/dependencies.py`): validates the JWT cookie, enforces CSRF on
  non-GET requests, loads the user. `workspace_id` always comes from the user's DB record, never from
  the client. Later phases must filter every query by it.
- **CSRF:** a random token is embedded in the JWT and mirrored in a readable `csrf_token` cookie; the
  frontend echoes it as `X-CSRF-Token`. Cookies are also `SameSite` (default `lax`).
- **Cookies:** `Secure` is automatic in production (`ENVIRONMENT=production`); startup refuses to run
  production without secure cookies.
- **Reference IDs** (`CUS-10001`) will be unique per workspace (compound unique index), each workspace
  having its own counter.
- **Errors** always look like `{"error": {"status", "message", "details?"}}`.
- Argon2 hashing runs in a worker thread so it doesn't block the event loop.

## Layout

`app/` backend (auth, dashboard now; company, documents, customers, research, outreach next),
`frontend/` HTML + `css/` + `js/` (ES modules; `js/pages/` per page), `uploads/` local file storage, `tests/`.

## Known limits (intentional for Phase 1)

No login rate limiting yet, no password reset, one admin per workspace. Lucide icons and the font load
from CDNs, so the UI needs internet access.


---

# Phase 2: General Research

## Try it

1. Register in the app (this creates your workspace).
2. Seed sample data into that workspace (**overwrites its products, plans, ICP and strategy**):
   ```
   python scripts/seed_sample_data.py --email you@example.com        # add --reset to recreate
   ```
   It prints a URL per sample customer (all fictional, `.example` domains, flagged "Sample data").
3. Open **Customers** (or the dashboard) -> a customer -> **Run General Research**. Use **Parameters** to
   enable/disable criteria. Open previous reports from the history table; **Refresh research** adds a new report.

Expected results with the sample configuration (Starter / Professional / Enterprise):

| Customer | Employees | Expected plan | Why |
|---|---|---|---|
| Brightleaf Studio | 12 | Starter | in Starter's range; its two connectors cover the stated tools; cheapest plan that fits |
| Meridian Retail Group | 240 | Professional | Starter is too small and lacks the Salesforce/Snowflake connectors |
| Atlas Freight Systems | 4,800 | Enterprise (provisional) | Kafka connector exists only in Enterprise; SSO/multi-region needs are *inferred* |
| Quillbright Learning | unknown | none (insufficient data) | cannot size without an employee count; low-confidence fit score |

## Tests

```
pip install -r requirements-dev.txt
pytest
```
Engine tests need nothing. API tests (persistence, workspace isolation, refresh/history, error handling) use a
real MongoDB at `mongodb://localhost:27017` (override with `TEST_MONGODB_URI`), one throwaway database per test, and
skip themselves if MongoDB is unreachable.

## AI (optional)

Set `LLM_PROVIDER` (`anthropic` or `openai`), `LLM_API_KEY`, `LLM_MODEL` in `.env`. Without them research still
runs fully on deterministic rules and the report says AI was skipped. With them, the LLM is used for two narrow
jobs only (qualitative use-case rating, and summary/opportunities/pain points/sales approach). Its JSON is validated
with Pydantic; points must cite real customer fields or they are dropped; a rating with no cited evidence is
downgraded; invalid output triggers one retry, then falls back to the rule-based result. Customer text is fenced
as untrusted data in the prompt.

## How the engine decides

Code lives in `app/research/`, separate from routes and prompts.

- **Requirement signals** (`requirements.py`): *evidence* (the customer's known technologies from enrichment) or
  *inferred* (transparent rules: 3+ countries -> multi-region; 1,000+ employees -> SSO/audit). Inferred ones are
  always labelled as hypotheses and make the plan recommendation provisional.
- **Product relevance** (`matching.py`): weighted average of use-case relevance (0.5), requirement coverage (0.3)
  and industry match (0.2), over whichever parts have data. Products at 60+ are "recommended".
- **Fit score** (`scoring.py`, weights in `scoring_config.py`): industry 0.20, size 0.20, geography 0.10, ICP
  model/maturity 0.10, feature compatibility 0.20, use-case relevance 0.20. Dimensions with no data (or disabled)
  are excluded and the rest re-normalised; *coverage* sets confidence (high >= 85%, medium >= 60%). Override
  weights with `FIT_SCORE_WEIGHTS` in `.env`. The LLM never supplies a number that enters the score directly.
- **Plan choice** (`subscription.py`): rank by (1) hard violations: employee cap exceeded, evidence-based
  requirement missing, top product not included; (2) outside the plan's intended size; (3) inferred gaps; (4)
  price. So the cheapest plan that genuinely fits wins, never simply the biggest.
- **Provenance:** every report line is labelled Fact, Calculated, Inference, AI interpretation or Recommendation.

## Data contract for company configuration

Read from the `companies` document (models in `app/company/schemas.py`): `products[]` (name, description,
problems_solved, key_features, target_use_cases, competitive_advantages, integrations), `subscription_plans[]`
(name, price, currency, billing_frequency, included_features, `usage_limits` e.g. `max_employees` as a hard cap,
`min_employees`/`max_employees` as intended size, included_products), `icp` and `sales_strategy`. Customers store
research inputs in `basic_information` (industry, employee_count, business_model, business_maturity, description,
headquarters, headquarters_country, geographic_presence[], known_technologies[]). The company-configuration and
customer phases should write exactly these fields.

## API (all need login; writes need the CSRF header)

`POST /api/customers/{id}/general-research` (202) · `GET /api/customers/{id}/research-history` ·
`GET /api/research/{report_id}` · `GET /api/research/{report_id}/status` · `POST /api/research/{report_id}/refresh`
(202, creates a new report) · `GET /api/research/parameters` · read-only `GET /api/company`,
`GET /api/customers`, `GET /api/customers/{id}`.
Errors: `{"error": {"status", "message", "code?"}}`, e.g. `company_not_configured`, `customer_not_enriched`,
`research_in_progress`. Cross-workspace ids always return 404.

## Known limits

Research runs as an in-process background task (single server process). Reports left running by a restart are
marked failed on startup. A queue/worker can replace `BackgroundTasks` later without touching the pipeline. Keyword
matching is crude by design (it only backs up the AI rating). Pricing is listed but not scored: no customer budget
data exists. Currencies are not converted when ranking plans.


---

# Phase 3: Detailed multi-agent research

Click **Run Detailed Research** on a customer. Six agents run as a background job; the page shows progress and
per-agent status, then a 14-section report with numbered sources.

## Research modes (set in `.env`)

| `SEARCH_PROVIDER` | What runs | Use for |
|---|---|---|
| `simulated` | FICTIONAL data for the sample customers only. Everything is flagged *simulated*, confidence is always *low*, links are never shown, the report starts with a SIMULATED banner | trying the app without keys |
| `tavily` + `SEARCH_API_KEY` | Live news, hiring and web search plus the customer's own website | real research |
| blank | Only the customer's own website (company info, careers page, technology fingerprints). News/hiring/search agents report "skipped" | no keys |

Simulated mode is never a silent fallback: it only runs when you set it. For a quick demo set
`SEARCH_PROVIDER=simulated`, restart, run `python scripts/seed_sample_data.py --email you@example.com`, then run detailed
research on any sample customer (Atlas Freight shows the richest report, including a deliberate employee-count conflict).

## Agents (`app/research/agents/`) and tools (`app/research/tools/`)

| Agent | Responsibility | Tools it may use |
|---|---|---|
| company_intelligence | history, business model, offerings, market position, segments | website, web_search |
| growth_hiring | hiring activity, growing departments, new roles, expansion signals | website, job_search |
| news_developments | funding, acquisitions, partnerships, launches, leadership, expansion | news_search |
| technology_operations | technology evidence, operational activity, integration fit | website, job_search |
| business_opportunity | maps signals to product use cases, recommends products/plan, departments, decision-makers | none |
| report_generator | de-duplicates, flags conflicts, numbers sources, writes the report | none |

The first four run in parallel (shared request cache, so no page is fetched twice); then opportunity; then report.
Each agent has its own timeout and failure is isolated: if one fails, the report still completes and names the gap.
Tools only retrieve (website, web search, news, job search); agents interpret. An agent cannot use a tool it was not granted.

## How claims stay honest

- **The LLM cannot invent sources.** It may only cite evidence IDs the tools produced. URLs, dates, source names and
  excerpts are attached by the backend. A finding that cites nothing real is dropped.
- **Confidence is capped by evidence, not by the LLM:** the company's own site can reach *high*; dated news within 12
  months is *medium*; search snippets and job-search results are *low*; undated or older than a year is *low*;
  simulated data is always *low*; two independent domains raise a finding one level.
- **Every finding says how it was produced:** reported by a source, rule-based inference, or AI interpretation, and
  every report line is labelled Fact / Calculated / Inference / AI interpretation / Recommendation.
- **No technology is claimed without a marker** (script URL, HTTP header) or a mention in job/careers text, shown as evidence.
- **Hiring counts are lower bounds** from public pages; a hiring signal is never presented as proof of a need.
- **Conflicts are flagged, not resolved** (e.g. the site says 7,000 people, enrichment says 4,800).
- Retrieved text is treated as untrusted data (sanitised, fenced in prompts, never followed as instructions).

## Safety of the website tool

http/https only, ports 80/443 only, every resolved address must be public, the request is pinned to the validated IP
(defeats DNS rebinding; checked against a local TLS server), redirects are re-validated, responses are size- and
time-capped, HTML only, `robots.txt` honoured, per-host rate limit, and a per-run budget of searches/fetches.

## Data

`research_reports` (type `detailed`) holds status, progress, per-agent execution details (tools used, evidence and
finding counts, limitations, errors), findings, numbered sources, conflicts, opportunities, product matches, fit score,
plan, the 14-section report, LLM and tool-mode info, and an immutable input snapshot. Each run also creates a
`research_jobs` document (status, stage, progress, error). Opening a report never re-runs anything; **Refresh** creates a
new report and keeps the old one.

## API

`POST /api/customers/{id}/detailed-research` (202) · `GET /api/research/jobs/{job_id}` ·
`GET /api/research/{report_id}` · `GET /api/research/{report_id}/status` (now includes `progress` and per-agent state) ·
`POST /api/research/{report_id}/refresh` (works for both types) · `GET /api/customers/{id}/research-history`.
New error codes: `research_tools_unavailable`, plus the Phase 2 ones.

## Tests

`pytest` runs 136 tests: SSRF/robots/redirect/size handling, the search provider (request shape, retries), tech
detection, agent grounding and confidence caps, parallelism and failure isolation, report invariants (every sourced line
has valid references; AI is never labelled fact), and MongoDB-backed API tests (persistence, jobs, refresh/history,
workspace isolation, crash recording, startup cleanup).

## Honest limits

- The Tavily request/response mapping is implemented to its documented API and tested against mocked responses, **but
  has not been run against the live service** (no key was available while building).
- The LLM paths are tested with scripted fake models, not a live model.
- `job_search` is not a job-board API: it reads public careers pages and search snippets, so hiring data is partial.
- Jobs run in-process; a worker can later call `service.run_detailed_job(job_id)` unchanged. A restart marks unfinished runs failed.
- Keyword matching for opportunities is crude by design; the LLM (if configured) adds grounded mapping on top.
- Simulated data exists only for the four sample customers.
