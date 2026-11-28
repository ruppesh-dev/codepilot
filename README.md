# AI-Assisted Coding Challenge Assessment Platform

Multi-tenant platform where candidates solve a coding task with an integrated AI assistant, run tests, debug an
injected bug and are scored out of 100 on outcomes **and** token-efficient prompting.

```
backend/    Python 3.12 · FastAPI · SQLAlchemy (SQLite) — layered per backend_architecture_guidelines.md
frontend/   React 19 + Vite 8 (Hexaware brand tokens)
start.sh    build UI + start API/UI on one port (:8000)
stop.sh     stop it
```

## Run

```bash
./start.sh    # http://localhost:8000  (UI + API together)
./stop.sh
```

Invite emails use `http://localhost:8000/?invite=…` — open in a browser **on this VM**.

First run creates `backend/.venv`, installs dependencies, generates `backend/.env` from `.env.example`, creates the
SQLite database (`backend/data/app.db`) and seeds demo data. Needs Python 3.12 and Node ≥ 20 (nvm's Node 20 is used
automatically if present).

### AI configuration (one Azure AI Foundry deployment for every LLM call)

Edit `backend/.env`:

```
AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_DEPLOYMENT=gpt-5.3-codex
AZURE_OPENAI_API_VERSION=        # empty → /openai/v1 route; or e.g. 2025-04-01-preview
AZURE_OPENAI_API_MODE=responses  # responses | chat
```

Candidate chat, debug help and the rubric judge all use this deployment with different prompt templates
(`backend/modules/ai_module.py` → `PROMPTS`). Without a key the deterministic **MockProvider** answers (returns the
challenge's reference solution), so the whole flow runs offline; failures also fall back to it.

## Demo accounts (seeded)

| Persona | Login | Where |
|---|---|---|
| Hexaware Super Admin | `super@hexaware.com` / `Hexaware@123` | `/platform` |
| TCS Org Admin (Hexaware-managed AI) | `admin@tcs.com` / `Tcs@12345` | `/org` |
| CTS Org Admin (BYOM) | `admin@cts.com` / `Cts@12345` | `/org` |
| Candidates | landing page `/` → **Get started** → `/login` → **email + access code**: `asha.nair@example.com` / `ASHA-2026`, `rahul.verma@example.com` / `RAHUL-2026`, `devika.menon@example.com` / `DEVIKA-2026` (TCS); `priya.s@example.com` / `PRIYA-2026`, `karthik.r@example.com` / `KARTHIK-2026` (CTS). The emailed link is `/?invite=<token>` (e.g. `/?invite=demo-tcs-asha`) | workspace |

**Entry points:** `/` is the single landing page; **Get started** leads to `/login` (candidate sign-in: email + access code).
The **Organization login** button in the header opens `/org-login`, where Super Admins and Org Admins sign in with email +
password and are routed to `/platform` or `/org` by their role. Every header has a light/dark switch (default light, choice is remembered).
In development (`APP_ENV=development`) the organization login also shows **one-touch buttons** for Super Admin, Org Admin · TCS
and Org Admin · CTS; they are served by `GET /api/auth/demo-accounts`, which returns nothing in any other environment. Org admins copy each candidate's link, email and access code from the assessment's invitation table.

The candidate workspace has separate **Coding AI** and **Platform help** tabs. Platform help answers CodePilot usage questions only; coding-task or unrelated questions are refused. Its calls do not use the candidate's assessment token budget.

**Prompt history** replaces the tips panel and shows each coding prompt's character/word count,
input tokens (including model context), output tokens, and total consumption for the current
challenge. It never displays prompt or response text, and remains visible during debugging.
Each message starts collapsed, showing its total token usage; expand it to see the counts
and input/output breakdown.

Coding AI first checks whether the current prompt is relevant and sufficiently clear.
Implementation requests must state the function's intended behaviour, input arguments/format
and expected return value/format. Targeted changes must identify the change and give a failing
input with expected/actual output or a specific error. Vague or unrelated requests receive
clarification/refusal without calling the code generator. The task statement and previous turns
cannot fill in an unclear current prompt. Prompt-check tokens are included in the existing
meter and private usage history. An unavailable or malformed check fails closed; mock/fallback
providers never supply the assessment's reference solution to candidates. Coding AI remains
disabled during debugging.
The coding prompt composer uses a compact two-line input; longer messages scroll inside
the field rather than expanding the panel.

The Tests panel shows sample input/expected-output boxes and a separate **Try your own input**
runner. Supply function arguments as a JSON array (e.g. `[5]`, or `[[1, 2, 3]]` for one list
argument). Custom runs execute the editor code in the same sandbox but do not add scored test
runs or unlock debugging. Python only; session deadlines and restrictions still apply.

At `00:00`, the workspace locks the editor and submits its latest contents, then shows the
result or moves to the next challenge. Submission failures remain visible and retry
automatically. Submissions include the challenge index so retries cannot submit the next
challenge accidentally; the server records submissions at or after the deadline as automatic.

Seeded platform challenges (validated: reference passes all tests, bug fails only debug tests): **Merge Intervals**,
**Valid Parentheses**, **Top-K Frequent Words**.

Candidate batch uploads accept only genuine `.xlsx` workbooks. On the first worksheet, put
`email` in A1 and one email ID per row below it. Only column A is imported; other columns
and sheets are ignored. Invalid or duplicate email IDs reject the upload with row-specific
errors. Existing candidate names and mobile numbers are preserved; new candidates use their
email username as their display name. Download the matching **Sample Excel** from Candidates or the
upload dialog.

## Backend layout (strict)

```
backend/
├── main.py                  app factory, startup (logging → tables → seed), serves frontend/dist in prod
├── routers/                 API entry points → call the matching service only
│   ├── deps.py              JWT → CurrentUser, role guards
│   ├── auth_router.py       /api/auth
│   ├── platform_router.py   /api/platform  (SUPER_ADMIN)
│   ├── org_router.py        /api/org       (ORG_ADMIN, org_id from JWT)
│   ├── candidate_router.py  /api/assess    (CANDIDATE)
│   └── health_router.py
├── services/                business logic & orchestration (auth, platform, org, candidate, seed)
├── modules/                 core processing: auth (JWT/bcrypt), policy (min-merge limits), ai (gateway, context
│                            builder, hints), execution (+ execution_harness.py run in an isolated process),
│                            scoring (explainable 40/10/30/20), bug (injection), report (Excel)
├── db_operations/           models.py (ORM) + per-feature query files, all tenant queries filter by org_id
├── schemas/                 Pydantic request/response contracts
├── config/                  config.yaml (+ ${ENV} interpolation), config.py, logger_config.py, database.py
└── logger/                  backend.log, rotated daily → backend_YYYY-MM-DD.log, 30-day retention
```

Dependency rules: router → service → (module | db_operations). Routers never touch the DB or modules.

## Key API

```
POST /api/auth/login                          GET  /api/auth/me
GET|POST /api/platform/orgs                   PUT  /api/platform/orgs/{id}/entitlements   POST /api/platform/orgs/{id}/admins
GET|POST /api/platform/challenges             PUT  /api/platform/challenges/{id}
POST /api/platform/challenges/{id}/validate|publish|assign|unassign
GET  /api/platform/ai-connection              POST /api/platform/ai-connection/test        GET /api/platform/analytics
GET  /api/org/limits  /api/org/challenges     POST|PUT /api/org/challenges[/{id}]
POST /api/org/challenges/{id}/clone|validate|publish
GET|POST /api/org/assessments                 GET|POST /api/org/assessments/{id}/invitations
GET  /api/org/assessments/{id}/results        GET  /api/org/assessments/{id}/export.xlsx
GET  /api/org/sessions/{id}/replay            PATCH /api/org/sessions/{id}/score           GET /api/org/analytics
GET  /api/assess/invite/{token}               POST /api/assess/login {email, access_code, invite_token?}
GET  /api/assess/session   POST /api/assess/prompt | help-chat | code | run | submit | integrity   GET /api/assess/result
POST /api/assess/run-custom {code, args}        # custom inputs, no scoring
```

Interactive docs: `http://localhost:8000/api/docs`.

## Scoring (explainable, per component)

The Platform overview's policy card includes an aligned glossary table for PQ (Prompt Quality),
PI (Prompt Improvement), TC (Test Cases) and DT (Debug Test Cases), with configured maximum
points and a plain-language explanation of each scoring area.

| Component | Pts | Evidence |
|---|---|---|
| Prompt Quality | 40 | clarity, I/O constraints, edge cases, conciseness, context hygiene (heuristics + optional LLM judge) |
| Prompt Improvement | 10 | refinements that raised pass rate, targeted failures, convergence speed, regressions |
| Test Cases | 30 | public ×10 + hidden ×20 on the final code |
| Debug Test Cases | 20 | debug tests passed, time to fix, debug-phase tokens, size of the fix |

## Brand (Hexaware Brand Guidelines Q1 2024)

All public, admin and candidate pages use consistent 400 ms eased entrance transitions,
including preflight, workspace, completion and error screens. Public headers and admin
sidebars remain stationary during navigation. Reduced-motion preferences disable page
animations and stagger delays.
Shared tables align numeric headers and values to the right, use tabular numerals, and
honour centered columns consistently. Super Admin administrator tables label their action column.

Tokens live in `frontend/src/styles/index.css`; use the variables, not raw hex. Manrope headings (never Bold),
Heebo body, `<Button>`, `<Logo>`, `lucide-react` icons at `strokeWidth={1.5}`.

The browser-tab icon uses the supplied ninja logo, cropped and centered on a transparent
square in `frontend/public/favicon.png`, with multi-size `favicon.ico` as a fallback.
# codepilot
# codepilot
