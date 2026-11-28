# AI-Assisted Coding Challenge Assessment Platform — Project Context

> Purpose of this file: a single, complete hand-off document for anyone (human or AI assistant) continuing this
> project. It records the problem, the decisions already taken, the architecture, every flow, the data model, the API,
> the scoring and token engines, the current status and the agreed next steps. Read it fully before changing code.
>
> Last updated: 2026-11-27 (end of "basic cut" milestone).

---

## 1. Problem statement (what we are building)

Organizations want to assess how well developers **work with AI**, not just whether they can code. The platform lets a
candidate prompt an integrated AI assistant to generate code, run predefined tests, refine prompts until tests pass,
then debug an intentionally injected bug. Performance is scored out of 100 with **explainable** evidence, and the
platform tracks and optimizes **token consumption**, showing the candidate a live budget meter with efficiency hints.

### Minimum demo scope (hackathon requirements)
1. Configure and launch one challenge; show prompt-driven code generation, execution, iterative prompt improvement.
2. Run predefined tests, inject one reproducible bug after first success (now: when the candidate chooses to start the debug round), demonstrate debugging and resubmission.
3. Explainable score out of 100: Prompt Quality (40), Prompt Improvement (10), Test Cases (30), Debug Test Cases (20).
4. Token tracking + at least one context-reduction technique; live token meter, usage warning, prompt-efficiency
   guidance; scorecards for **five synthetic candidates** incl. token usage; **Excel export**.

Bonus: configurable budgets + cost analytics, adaptive context management / compression suggestions, multiple AI
providers, calibrated rubric checks, concurrency, queue-based execution, auto-recovery.

Reference workflow: HirePro assessment workflow and scoring model.

---

## 2. Business model: three personas, multi-tenant

```
HEXAWARE (Super Admin) ── owns platform, AI infra, policies, challenge library, cross-tenant analytics
   │ onboards + entitles + assigns challenges
   ├── TCS (Org Admin)  ── Hexaware-MANAGED AI (Hexaware key, monthly quota, billable)
   └── CTS (Org Admin)  ── BYOM (org's own model/key; usage tracked, not billed by Hexaware)
          │ schedules assessments, invites candidates, reviews scorecards, exports Excel
          └── Candidates ── join via invite link, use AI workspace, debug injected bug, submit
```

| Persona | Role constant | Can |
|---|---|---|
| Hexaware Super Admin | `SUPER_ADMIN` | Create/suspend orgs, set entitlements, create org admins, author/validate/publish platform challenges, assign challenges to orgs, test AI connection, see platform-wide analytics (aggregates per org), audit log |
| Organization Admin | `ORG_ADMIN` | See assigned challenges (hidden tests masked), **clone and edit** into private copies, **create/validate/publish own challenges** (when entitled), create assessments **within plan limits**, invite candidates, see results/scorecards/replay, override scores (audited), export Excel, see org analytics & quota |
| Candidate | `CANDIDATE` | Open invite link → consent → timed session → AI chat, editor, tests, token meter, hints → bug injected → debug → submit → see result per org's visibility setting |

### Challenge ownership
- **Platform challenge** (owner `PLATFORM`): authored by Hexaware, versioned, read-only for orgs. Hidden tests are
  masked for org admins.
- **Org challenge** (owner `ORG`): created by cloning (`source_challenge_id` points at the original) or authored by
  the org (if entitled). Fully editable by that org only.
- Assessments pin `challenge_version`, so editing a published platform challenge (which bumps version and returns it
  to DRAFT) does not change running drives.

### Policy inheritance (strictest wins)
```
Platform policy (config.yaml)  caps  Org entitlement  caps  Assessment settings  →  candidate session budget
 max_tokens/session 50,000           TCS 30,000              TCS drive 20,000          effective 20,000
 max_duration 180 min                TCS 120 min             90 min
```
Checked on write (API returns 422 with a human message) and at runtime (AI gateway checks session budget and, for
MANAGED orgs, the monthly quota before every call).

---

## 3. Tech stack & repository layout

```
Codebase/
├── backend/                 Python 3.12 · FastAPI · SQLAlchemy 2 · SQLite (backend/data/app.db)
├── frontend/                React 19 · Vite 8 · react-router 8 · lucide-react · Hexaware brand CSS tokens
├── docs/PROJECT_CONTEXT.md  this file
├── start.sh / stop.sh       single port: build UI + uvicorn serves API+SPA on :8000
├── logs/                    process stdout (backend.out, frontend.out), pid files
└── README.md
```

Environment notes: system Node is 18; Vite 8 needs Node ≥ 20, so `start.sh` prepends `~/.nvm/versions/node/v20*/bin`
to PATH. Python venv is `backend/.venv` (created with `uv` if available). Docker exists on the host but is not used yet.

### Backend architecture (STRICT — from the team's `backend_architecture_guidelines.md`)

```
Frontend → routers/x_router.py → services/x_service.py → modules/x_module.py
                                                        → db_operations/x_db_operations.py
                                 schemas/x_schema.py (request/response contracts)
```
Rules: routers hold no business logic and never touch DB or modules; services orchestrate; modules are pure core
processing with no DB access; all queries live in `db_operations/`; secrets only via env; logging only through
`config/logger_config.py`. When adding feature `X`: create `x_schema.py`, `x_router.py`, `x_service.py`,
`x_module.py` (if needed), `x_db_operations.py` (if needed). Raise `services.errors.ServiceError(message, status)` for
application errors; `main.py` converts it to JSON `{detail}`.

```
backend/
├── main.py                       app factory; lifespan: logging → create_all → seed; ServiceError handler;
│                                 serves ../frontend/dist (SPA fallback) when the build exists
├── config/
│   ├── config.yaml               non-secret config with ${ENV_VAR} placeholders (app, security, database, logging,
│   │                             ai, platform_policy, execution)
│   ├── config.py                 loads .env (python-dotenv), interpolates YAML, validates → `settings`;
│   │                             fails fast if JWT_SECRET / APP_ENCRYPTION_KEY missing; dev defaults for the rest
│   ├── logger_config.py          TimedRotatingFileHandler, midnight rotation, 30-day retention,
│   │                             files logger/backend.log → backend_YYYY-MM-DD.log; uvicorn loggers routed through it
│   └── database.py               engine, SessionLocal, Base, get_session() dependency; SQLite WAL + FK pragmas
├── routers/
│   ├── deps.py                   current_user (Bearer JWT → CurrentUser), require_role, require_super_admin/org_admin/candidate
│   ├── health_router.py          GET /api/health (reports ai_provider azure|mock)
│   ├── auth_router.py            /api/auth/login, /api/auth/me
│   ├── platform_router.py        /api/platform/*   (SUPER_ADMIN only, router-level dependency)
│   ├── org_router.py             /api/org/*        (ORG_ADMIN; org_id always from JWT, never from the request)
│   └── candidate_router.py       /api/assess/*     (invite endpoints public; rest CANDIDATE JWT)
├── services/
│   ├── errors.py                 ServiceError
│   ├── auth_service.py           login (admins only), resolve_current_user (admin or candidate token), me
│   ├── platform_service.py       orgs, entitlements (policy check), org admins, challenges CRUD/validate/publish/
│   │                             assign, AI connection status/test, platform analytics, audit
│   ├── org_service.py            limits, library (assigned+own), preview (hidden masked), clone,
│   │                             create/update/validate/publish org challenges, assessments (policy check),
│   │                             invitations (candidate cap), results, replay, override, xlsx, analytics
│   ├── candidate_service.py      invite_info, start_session, get_state, prompt (AI gateway), save_code, run_tests
│   │                             (+ bug injection), submit/_finalize (scoring), result (visibility), log_integrity
│   └── seed_service.py           demo data on empty DB (see §9)
├── modules/
│   ├── auth_module.py            bcrypt hashing, HS256 JWT create/decode
│   ├── demo_module.py            DEMO_ACCOUNTS (seeded org logins) + QUICK_ACCESS labels, shared by seed_service and auth_service
│   ├── policy_module.py          Limits dataclass, platform_limits, effective_org_limits (min), validate_assessment_settings
│   ├── ai_module.py              estimate_tokens, jaccard/overlap similarity, PROMPTS (per purpose), LLMResult,
│   │                             MockProvider, AzureProvider, get_provider/generate (fallback), estimate_cost_usd,
│   │                             extract_code, parse_json_object, build_context (context reduction), focus_function,
│   │                             compute_hints (H1–H6), budget_state
│   ├── execution_module.py       run_tests (subprocess, rlimits, timeouts), validate_challenge
│   ├── execution_harness.py      standalone script run with `python -I`; exec code, call entrypoint per test, JSON out
│   ├── scoring_module.py         assess_prompt, score_prompt_quality, score_prompt_improvement, score_test_cases,
│   │                             score_debug, compute_total, changed_line_count
│   ├── bug_module.py             inject_bug (strategy 1: predefined buggy code), regression_notice
│   └── report_module.py          build_assessment_workbook (openpyxl, 6 sheets)
├── db_operations/
│   ├── models.py                 all ORM models + constants (see §4)
│   ├── auth_db_operations.py / platform_db_operations.py / org_db_operations.py / candidate_db_operations.py
└── schemas/                      auth_schema, platform_schema, org_schema, candidate_schema (Pydantic v2)
```

### Frontend layout
```
frontend/src/
├── App.jsx                       routes (see §6) wrapped in AuthProvider
├── services/api.js               fetch wrapper: /api base, Bearer token per scope ('admin' | 'candidate'), ApiError{status,detail}
├── services/auth.js              localStorage tokens: admin (token+user) and candidate (token+sessionId); ROLE_HOME
├── hooks/useTheme.jsx            ThemeProvider/useTheme: sets <html data-theme>, persists in localStorage ('aca.theme', default light)
├── hooks/useAuth.jsx             AuthProvider, useAuth, RequireRole guard
├── utils/markdown.js             tiny markdown→HTML for challenge statements
├── components/ui/ui.jsx|css      Card, StatTile, Badge(+STATUS_TONE), Table, Field/Input/Select/Textarea, Alert,
│                                 Modal, Progress, Tabs, PageHeader, Loading, useAsync, formatDate, formatNumber
├── components/AppShell/          portal layout (dark sidebar + content) used by /platform and /org
├── components/Panel/             workspace panel: header bar + minimize / maximize controls (see §5.3 step 3)
├── components/PublicLayout/      shell of the public pages: header + body on ONE continuous backdrop (`--page-bg`)
├── components/LuminousParticleOcean/  animated 3D particle-ocean background (three.js). Used ONLY by PublicLayout, so the
│                                 landing, candidate login and organization login share one continuous ocean; every other
│                                 page keeps its plain/gradient background. Lazy-loaded (own ~135 KB gz chunk).
├── components/PublicHeader/      transparent header: logo, ThemeToggle, Organization login / Candidate sign in
├── components/ThemeToggle/       sun/moon switch (also in the portal sidebar and the workspace header)
├── components/Button|Logo        brand components from the starter
├── styles/index.css              Hexaware brand tokens (Manrope headings ≤600 weight, Heebo body)
└── pages/
    ├── Home/ (landing + Get started)  Login/ (CandidateLogin = /login, OrgLogin = /org-login)  NotFound/
    ├── Platform/  PlatformDashboard, PlatformOrganizations, PlatformChallenges (+Platform.css)
    ├── Org/       OrgDashboard, OrgChallenges, OrgAssessments, OrgAssessmentDetail, OrgSessionReplay (+Org.css)
    └── Candidate/ Workspace (+Candidate.css)
```

---

## 4. Data model (`backend/db_operations/models.py`)

All IDs are 32-char UUID hex strings. Timestamps are naive UTC. JSON columns via SQLAlchemy `JSON`.

| Table | Purpose / key fields |
|---|---|
| `organizations` | name, slug, status ACTIVE/SUSPENDED, ai_mode MANAGED/BYOM |
| `org_entitlements` | org_id, max_tokens_per_session, max_duration_min, monthly_token_quota, max_candidates, allow_org_challenges, allowed_languages |
| `users` | email, name, password_hash, role, org_id (null for super admin), status |
| `ai_connections` | owner_type PLATFORM/ORG, provider_type, endpoint, deployment, api_version, api_mode, api_key_enc (empty; platform key comes from env), prices, status, last_test_result |
| `challenges` | owner_type, owner_org_id, source_challenge_id, version, status DRAFT/PUBLISHED, title, statement (markdown), difficulty, **language** (`python` \| `javascript` \| `java` \| `any` — `any` lets the candidate pick in the workspace), entrypoint, starter_code, reference_solution, default_duration_min, default_token_budget, rubric_weights, validation_report |
| `test_cases` | challenge_id, kind PUBLIC/HIDDEN/DEBUG, name, args (JSON list), expected (JSON), weight, order_index |
| `bugs` | challenge_id (1:1), title (shown to candidate as "regression report"), description, buggy_code, hint |
| `challenge_assignments` | challenge_id × org_id |
| `assessments` | org_id, challenge_id, challenge_version, name, window_start/end, duration_min, token_budget, results_visibility NONE/SCORE_ONLY/FULL, status |
| `candidates` | org_id, email, name (same email in two orgs = two records; privacy by design) |
| `invitations` | org_id, assessment_id, candidate_id, token (raw, so admins can copy the link — hash before production), **access_code** (candidate credential, unique, e.g. `K7Q2-9XMD`; stored raw so admins can share it — hash before production; nullable only for pre-existing rows, backfilled at startup), expires_at, status INVITED/OPENED/IN_PROGRESS/SUBMITTED |
| `sessions` | org_id, assessment_id, candidate_id, invitation_id, status IN_PROGRESS/SCORED, phase BUILD/DEBUG/SUBMITTED, started_at, deadline_at, bug_injected_at, submitted_at, token_budget, tokens_used, tokens_saved, current_code, pre_bug_code, **selected_language** (active editor language; locked from challenge or chosen when challenge.language=`any`) |
| `prompts` | session_id, seq, phase, text, response_text, extracted_code, input/output/cached/reasoning tokens, naive_tokens, latency_ms, similarity_to_prev, hints (JSON), quality (JSON heuristics + techniques), provider |
| `code_versions` | session_id, seq, source STARTER/AI/MANUAL/BUG_INJECTED, code, prompt_id |
| `test_runs` | session_id, code_version_id, phase, scope PUBLIC/PUBLIC_DEBUG/FINAL, results (JSON), public/hidden/debug pass & total |
| `integrity_events` | session_id, event_type PASTE/TAB_BLUR/TAB_FOCUS/IDLE/DEVTOOLS/COPY, meta |
| `scores` | session_id (1:1), four components, total, explanation (JSON per component with items[criterion, earned, max, evidence] + meta), overrides (JSON), reviewed_by |
| `token_ledger` | org_id, session_id, mode MANAGED/BYOM, purpose CANDIDATE_CHAT/JUDGE/CONNECTION_TEST, tokens, cost_usd |
| `audit_logs` | actor, role, org_id, action, target, meta |

Tenant isolation: every org-scoped query in `org_db_operations.py` / `candidate_db_operations.py` filters by
`org_id` taken from the JWT. Verified: TCS admin requesting a CTS assessment or replay → 404; org admin calling
`/api/platform/*` → 403; candidate token only reaches its own session.

---

## 5. End-to-end flows

### 5.1 Super Admin (Hexaware)
1. Landing page `/` → **Organization login** button (top bar) → `/org-login` (shared with Org Admins; role decides the
   portal) → `/platform`.
2. **Dashboard**: KPIs (orgs, active assessments, live/total sessions, tokens & AI cost this month), **AI connection**
   card (provider, deployment, masked endpoint, status, *Test connection* button → real call `connection_test`),
   platform policy, usage-by-organization table (managed billable vs BYOM customer-paid, quota %).
3. **Organizations**: create org (name, AI mode, entitlements — rejected with 422 if above platform policy), edit
   entitlements, suspend/activate, add org admin (email + temp password), list admins, tick/untick assigned
   published challenges per org.
4. **Challenge Library**: create/edit platform challenge (tabs Task / Tests / Reference & bug), **Validate** (runs
   reference against all tests — must pass 100%; runs buggy code — must still pass PUBLIC and fail ≥1 DEBUG test),
   **Publish** (requires validation ok + public tests + debug tests + bug), assign to orgs. Editing a published
   challenge → version+1, back to DRAFT.

### 5.2 Org Admin (TCS / CTS)
1. Login → `/org`. **Dashboard**: assessments, invited, submitted, avg score, tokens saved, plan limits, monthly quota
   meter (MANAGED only), correctness-vs-tokens table.
2. **Challenge Library**: tabs *Assigned by Hexaware* (preview with hidden tests masked, **Clone**) and *My organization*
   (**New challenge** with **AI challenge helper**, **Edit**, **Validate**, **Publish**, **Delete**). Org-authored
   challenges are `owner_type=ORG`; drafts must be validated and published before they can be scheduled. Editing a
   published org challenge bumps version and returns it to DRAFT (same versioning rule as platform). Delete is allowed
   only for org-owned challenges not referenced by any assessment. Requires entitlement `allow_org_challenges`. AI
   assist (`POST /org/challenges/assist`, purpose `challenge_author`) fills a draft from a brief; usage is ledgered as
   `CHALLENGE_AUTHOR` against the org (MANAGED quota enforced).
3. **Assessments**: wizard — **published** challenge only, name, window (datetime-local), duration (hint shows plan max),
   token budget (hint shows plan max; server rejects above-limit with message e.g. "Token budget 40,000 exceeds your plan
   limit of 30,000"), results visibility. Admins can **Delete** an assessment (confirmation popup; stronger warning when
   candidates are in progress — must confirm to remove live sessions and related data).
4. **Assessment detail**: *Candidates & links* tab (invite via "Name, email" lines; each gets unique link
   `/?invite=<token>` plus an **access code**; **Copy invite** copies link + email + code; status; Review link) and *Results* tab (sortable scorecard table: total, four
   components, tokens used/budget, tokens saved, prompts, integrity flags, reviewed). **Export Excel**.
5. **Session replay** (`/org/sessions/:id`): KPI tiles, scorecard with per-criterion evidence, token sparkline with
   budget line, integrity timeline, final code, full chronological timeline (prompts with hints, AI responses, code
   versions, test runs, bug injection, submit). **Override a score** (component, new value ≤ max, mandatory reason;
   audited; total recomputed; marked reviewed).

### 5.3 Candidate
1. Clicks the emailed link `/?invite=<token>` → landing page ("<org> invited you to <assessment>") → **Get started** →
   `/login?invite=<token>`, which shows the assessment facts (org, name,
   duration, token budget, window; no candidate name before sign-in) and a **Sign in** card: **email + access code** +
   consent checkbox → `POST /assess/login`. Credentials = the invitation's access code AND the candidate's email
   (case-insensitive), plus the link token when present; any mismatch → generic 401 "Invalid email or access code".
   Opening the page without a link also works (the code alone identifies the invitation). Invite status → OPENED.
   Signing in again after a refresh/crash resumes the same session (server timer keeps running); after submit it
   shows the result page.
2. Sign-in (inside the window) → server creates session (deadline = min(now+duration, window_end), budget = min(assessment, platform)),
   stores STARTER code version, issues candidate JWT (role CANDIDATE, session_id). Redirect to workspace.
3. **Workspace** (`/workspace`): header (phase stepper ① Build ② Debug ③ Submit, server-synced
   countdown, Submit); left: Problem (markdown) + AI chat with composer (live ≈token estimate,
   Ctrl+Enter); middle: editor (textarea with gutter, Tab inserts 4 spaces, autosave every 10 s when changed, paste
   >80 chars logged) + Tests panel; right: **Token meter** (remaining/budget, % bar, level badge normal/warning/
   critical/exhausted, tokens saved, cached tokens, per-request bar sparkline) + **Prompt efficiency** hints.
   **Panels (user-friendly layout):** every panel has a header bar. *Problem, AI assistant, Tests, Token budget, Prompt
   efficiency* can be **minimized** (collapse to their header; a minimized Token budget still shows "N left" in its bar;
   clicking a minimized bar restores it; if all panels of a column are minimized the column narrows). *Problem, AI
   assistant, Editor, Tests* can be **maximized** (fills the work area, other panels fade out and become inert; Esc
   restores). Sizes animate (CSS grid track interpolation), minimized state is remembered in localStorage
   (`aca.ws.panels`), maximize is per visit, and on narrow screens panels simply stack (minimize only).
   **Pre-check (/preflight, between sign-in and workspace):** `pages/Candidate/Preflight.jsx` + `Preflight.css`.
   A 4-step wizard with an animated progress indicator and slide transitions (forward from the right, Back from the left):
   (1) **Instructions**: detailed explanation of what the candidate will do (challenge list, minutes, org instructions),
   how each challenge works (build with AI, pass public tests, optional debug round, submit), the token budget,
   how the 100 points are scored (40/10/30/20), the workspace, and the rules/integrity notes. The acknowledgement
   checkbox stays locked until the end of the page has been scrolled into view (IntersectionObserver).
   (2) **Camera test**, run on its own (getUserMedia video only): mirrored preview, Live badge, the candidate must
   confirm "Yes, I can see myself". (3) **Microphone test**, run on its own (audio only; the camera is already off):
   pulsing orb + 24 bars driven by a Web Audio analyser (levels written to a CSS variable, no React re-render); passes
   automatically once speech above a threshold is heard for ~0.6 s. (4) **Start**: checklist of the three checks, then
   Start assessment fades into the workspace. A step is skipped when the assessment does not require that device.
   Specific help per getUserMedia error (blocked, no device, in use). The server flags (`webcam_ok`, `mic_ok`) are
   sent with POST /assess/ready.
   **Public-page background (Luminous Particle Ocean):** `components/LuminousParticleOcean/` (built from the Apex UI Kit prompt,
   written by hand rather than via the `apex-ui-kit` CLI; plain CSS instead of Tailwind). A square grid of `sphereCount`² glowing
   spheres in one InstancedMesh, swelling on its own and rippling + lighting up under the pointer (a moving PointLight plus an
   outward ring); with no pointer movement for 2.6 s a virtual pointer drifts. Props: `sphereCount` (spheres per side, 100),
   `sphereColor`, `interactionStrength` (15), `separation` (4), `bgColor1`, `bgColor2`. `PublicLayout` passes a dark pair
   (#2aa8ff on #050a30 to #0b1650) or a light pair (#3c2cda on #f7f8ff to #e4f3fb) from `useTheme()`; a theme switch eases the
   palette (and the CSS gradient via registered `@property --lpo-1/--lpo-2`) instead of jumping. Safeguards: decorative
   (`aria-hidden`, pointer-events none, listens on `window`), renders ONE still frame under `prefers-reduced-motion`, pauses in
   hidden tabs, DPR capped at 1.75, fewer spheres below 700 px, a frame-rate governor that drops the far rows (hidden by fog) if
   the device cannot hold ~30 fps, scene disposed (and the WebGL context released) on unmount, and if WebGL is unavailable the
   page simply keeps the CSS gradient (`data-webgl="unavailable"`). A `.public__veil` wash keeps text readable over the particles.
   **Text on the ocean:** anything that sits directly on the particles gets the `.on-ocean` class (landing hero, candidate sign-in
   intro; defined in `PublicLayout.css`): full-strength `--text` colour, regular/medium weight, and a soft halo in the page colour
   (text-shadow) so a dot behind a letter never swallows it; buttons and alerts opt out of the halo. The landing's three feature
   points are frosted chips (translucent card + backdrop blur) instead of bare text. Measured behind the text (pixels with the
   text hidden): paragraph ~6.5:1 -> ~17:1, feature points worst case 2.8:1 -> 12.9:1 (WCAG AA is 4.5:1). Default muted/light
   text styles are only for plain backgrounds; don't use them over the ocean.
   **Code editor:** Monaco (VS Code's engine), slim build in `components/CodeEditor/monacoSetup.js`: core editor +
   find, folding, comments, multi-cursor, bracket matching; syntax highlighting for ~80 languages (each a lazy chunk;
   `resolveLanguage()` maps names/aliases/file extensions, falls back to plain text). Deliberately NOT loaded:
   IntelliSense/autocomplete, hover, context menu, command palette (it contains Copy/Paste), drag-and-drop,
   paste-as, links. Themes `aca-light`/`aca-dark` follow the app theme. Loaded lazily only in the workspace (~3 MB chunk).
   Only Python runs tests today (`language_module.is_executable`); other languages can be edited and submitted.
   **Strict anti-copy (workspace only, while IN_PROGRESS):** `hooks/useAssessmentGuard.js` blocks copy / cut / paste,
   right-click, drag-and-drop, text selection outside the editor and prompt box, and Ctrl/Cmd+P/S/U, F12,
   Ctrl+Shift+I/J/C/K, Ctrl+Insert, Shift+Insert/Delete (PrintScreen cannot be blocked: the clipboard is wiped and it
   is logged). `CodeEditor` additionally blocks clipboard events in capture phase and traps the key bindings, and
   reverts injected text: a single edit > 150 chars, or >= 10 inserting edits within 100 ms (browsers deliver
   injected text one character at a time; human key-repeat is ~3 edits/100 ms; human-speed typing ends the lockout).
   The AI "Apply to editor" button is the sanctioned path (programmatic, not clipboard). Every attempt shows a short
   toast and is POSTed as an integrity event (COPY, CUT, PASTE, CONTEXT_MENU, DRAG, PRINT, SHORTCUT, DEVTOOLS; max one
   per type per 1.5 s). Server backstop: a MANUAL code save growing the file by > 400 chars that is not AI-applied
   code is recorded as LARGE_JUMP. Printing is disabled via @media print. Limits: a browser cannot stop screenshots,
   a second device, or a candidate disabling JavaScript; attempts are evidence for the evaluator, never auto-scored.
4. **BUILD**: prompt → gateway (see §7) → response with code block → **Apply to editor** (saves CodeVersion AI) →
   **Run tests** (PUBLIC only; pass/fail with expected vs actual or error).
5. **Debug round (candidate-initiated, NEVER automatic):** when a run passes every PUBLIC test, `RunResponse.debug_available`
   is true and a "Build round complete / All public tests passed" popup lists the passed tests and offers
   **Inject bug & start debugging** or **Not yet, review my code** (which leaves a persistent "Start debug round" banner;
   `SessionState.debug_available` is recomputed server-side, so it survives a reload). `POST /assess/debug-round` is
   rejected with 409 unless the latest run of the current challenge passed all public tests and the phase is BUILD.
   **The debug round is a clean slate:** the editor is replaced ENTIRELY by the challenge's bugged program (not an edit of the
   candidate's code; the editor's undo stack is reset so Ctrl+Z cannot bring the passing code back), the AI chat is cleared
   (`SessionState.chat`/`hints` and the model's context are limited to prompts created at/after `bug_injected_at`, via
   `_round_prompts`; duplicate-prompt hints compare only within the round), and there is NO candidate-facing History (the
   History button/modal and `SessionState.history` were removed; nothing in the API returns earlier code). The token meter
   and budget keep counting across both rounds. Everything (all prompts and every code version, incl. BUG_INJECTED) stays
   stored and visible to evaluators in the session replay, and scoring still reads all of it.
   On start: session.pre_bug_code saved, workspace code replaced by `bugs.buggy_code` (CodeVersion BUG_INJECTED), phase →
   DEBUG, `bug_injected_at` set (the debug clock for the Debug score starts here), debug tests run immediately, modal
   "🐞 Regression reported … Failing: test_a, test_b". Submitting during BUILD warns that Debug Test Cases (20 pts)
   will score 0. If the candidate never starts the round, `bug_injected_at` stays null and the debug component is 0.
6. **DEBUG**: targeted prompts (context builder sends only the entrypoint function + failing output) or manual edits
   → run until debug tests pass.
7. **Submit** (confirmation shows time/tokens left, last run) → final run of PUBLIC+HIDDEN+DEBUG → scoring → status
   SCORED. Auto-submit when the deadline passes (any call after deadline finalizes with current code; UI refreshes).
   Token budget exhausted → chat disabled, editing/running/submitting still allowed.
8. **Result page** per `results_visibility`: NONE (thank-you), SCORE_ONLY (total), FULL (four tiles with bars, every
   criterion's evidence, tokens used/saved).

---

## 6. Routes & API

### Frontend routes
```
/                      THE landing page: "Get started" → /login (carries ?invite=<token>); header: theme switch + "Organization login"
/login                 candidate sign-in (email + access code + consent)
/org-login             Super Admin + Org Admin login (email + password) → /platform or /org by role;
                       in development also one-touch buttons: Super Admin · Org Admin TCS · Org Admin CTS
/platform              Super Admin: index Dashboard · organizations · challenges
/org                   Org Admin: index Dashboard · challenges · assessments · assessments/:id · sessions/:id
/workspace             candidate workspace (requires the candidate session from sign-in)
/assess/:token         legacy invite links → redirect to /?invite=:token
```

### API (prefix `/api`; docs at `/api/docs`)
```
GET  /health
POST /auth/login {email,password} → {access_token,user}          GET /auth/me
GET  /auth/demo-accounts   one-touch sign-in list [{label,subtitle,email,password,role}]; [] unless APP_ENV=development

# SUPER_ADMIN
GET|POST /platform/orgs            GET|PATCH /platform/orgs/{id}      PUT /platform/orgs/{id}/entitlements
GET|POST /platform/orgs/{id}/admins
GET|POST /platform/challenges      GET|PUT /platform/challenges/{id}
POST /platform/challenges/assist {brief,...} → {draft,provider,usage}
POST /platform/challenges/{id}/validate | fix | publish | assign {org_id} | unassign {org_id}
GET  /platform/ai-connection       POST /platform/ai-connection/test
GET  /platform/analytics           GET /platform/audit?limit=

# ORG_ADMIN (org_id from JWT)
GET  /org/limits                   GET /org/challenges → {assigned:[],own:[]}     GET /org/challenges/{id}
POST /org/challenges/assist {brief,difficulty,language,...} → {draft,provider,usage}
POST /org/challenges               PUT /org/challenges/{id}
POST /org/challenges/{id}/clone | validate | fix | publish
DELETE /org/challenges/{id}      (own org challenges only; blocked if used by assessments)
GET|POST /org/assessments          GET /org/assessments/{id}
DELETE /org/assessments/{id}?confirm_in_progress=true  (409 if live sessions unless confirmed)
GET|POST /org/assessments/{id}/invitations {candidates:[{name,email}]}
GET  /org/assessments/{id}/results GET /org/assessments/{id}/export.xlsx
GET  /org/sessions/{id}/replay     PATCH /org/sessions/{id}/score {component,new_score,comment}
GET  /org/analytics

# CANDIDATE
GET  /assess/invite/{token}        (public assessment info; includes language_label + can_choose_language)
POST /assess/login {email,access_code,invite_token?} → {access_token,session_id}   (creates/resumes the session)
GET  /assess/session               POST /assess/prompt {text,current_code}
POST /assess/code {code,source:MANUAL|AI,prompt_id?}
POST /assess/language {language,reset_starter?}   (only when challenge.language=`any`; scoped to org allowed_languages)
POST /assess/run {code}            (Python only today; other languages can edit/submit) → includes debug_available
POST /assess/debug-round           candidate starts the debug round (409 unless all public tests passed in BUILD)
POST /assess/submit {code}         GET /assess/result              POST /assess/integrity {event_type,meta}
```
Error shape: `{"detail": "<human message>", "errors": {...optional}}`. Common statuses: 401 bad/missing token,
403 wrong role / org suspended, 404 not found or other tenant, 409 session already submitted / time up,
422 validation or policy violation, 429 token budget exceeded, 503 AI unavailable (nothing charged).

---

## 7. AI gateway & token engine (`modules/ai_module.py`, `services/candidate_service.prompt`)

### Provider strategy (decided)
**One Azure AI Foundry deployment and one API key for every LLM call**; each purpose has its own prompt template in
`PROMPTS`: `coding_assistant`, `debug_assistant`, `prompt_judge`, `connection_test`, `challenge_author` (admin challenge drafting).
Current deployment choice:
**`gpt-4.1-mini`** (cheap, fast, non-reasoning → predictable token accounting for candidate budgets). The `reasoning.effort` parameter is sent only to
reasoning deployments (`gpt-5*`, o-series); sending it to `gpt-4.1-mini` returns HTTP 400, which the mock fallback would
otherwise hide — check `provider` in the response/Prompt rows: `azure` = real model, `mock-fallback` = call failed. Alternatives
discussed: `gpt-5-mini` (reasoning model; set effort low; reasoning tokens count as output), `gpt-5.3-codex`
(stronger but costlier; good for admin-side validation), avoid `model-router` for candidate fairness.

Config (`backend/.env`, never commit real values; `.env.example` holds placeholders only):
```
AI_PROVIDER=azure
AZURE_OPENAI_ENDPOINT=https://<resource>.services.ai.azure.com      # root or full .../openai/v1/ both accepted
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_DEPLOYMENT=gpt-4.1-mini
AZURE_OPENAI_API_VERSION=        # empty → OpenAI client on <endpoint>/openai/v1 ; set → AzureOpenAI client
AZURE_OPENAI_API_MODE=responses  # responses (Responses API) | chat (Chat Completions)
AI_PRICE_IN_PER_1M / AI_PRICE_OUT_PER_1M  # used for cost analytics
```
`AzureProvider` maps usage into `LLMResult(input_tokens, output_tokens, cached_tokens, reasoning_tokens, latency_ms)`
for both API modes. `MockProvider` (used when no key, or on failure with `fallback_to_mock: true`) returns the
challenge's reference solution for coding purposes, a fixed JSON for the judge, "pong" for tests — so the whole demo
runs offline. `ledger` rows record provider-independent usage and cost.

### Gateway pipeline for `POST /assess/prompt`
1. Session active? Deadline passed → auto-finalize → 409.
2. Save manual edits if `current_code` differs (CodeVersion MANUAL).
3. Pre-check: estimate tokens (chars/4); remaining budget ≤ 0 → 429; estimate > remaining → 429.
4. `compute_hints` (zero-token, rule based) and similarity to previous prompts.
5. `build_context` → compact request + `naive_tokens_est` (what a full-history chat app would send).
6. `generate()` with `max_output_tokens = min(config, remaining − context)`; failure → mock fallback or 503.
7. Persist Prompt (+ heuristic quality facts + techniques), update `session.tokens_used` and `tokens_saved`
   (= naive − actual), add TokenLedger (mode = org.ai_mode, cost from prices).
8. Return response text, extracted code, usage, meter, hints, warning (70% / 90% / exhausted / single request >15%).

### Context-reduction techniques implemented (measured as `tokens_saved`)
| Technique | Where |
|---|---|
| Reusable system prefix (rules + statement first, stable → provider prompt caching; `cached_tokens` surfaced) | `build_context` |
| Current state only: latest code + latest failing tests, never all code versions | `build_context` |
| Rolling summary: only last 2 turns verbatim; older turns → deterministic one-line summary each (zero tokens) | `summarize_history` |
| Assistant turns trimmed: code blocks replaced by "[code applied to editor]" | `_trim_response` |
| Debug focus: in DEBUG phase only the entrypoint function (+imports) and failing output are sent | `focus_function` |
| Duplicate guard: Jaccard similarity > 0.85 → hint H3 (and penalized in hygiene score) | `compute_hints` |

### Hint rules (`compute_hints`, ids stored on each prompt)
H1 pasted problem statement · H2 pasted current code · H3 near-duplicate prompt · H4 asks for full rewrite while
tests partially pass · H5 failing tests but prompt doesn't reference them · H6 prompt > 500 tokens ·
H7 (service) single request > 15% of budget · budget levels: warning ≥70%, critical ≥90%, exhausted 100%.

---

## 8. Execution & scoring

### Execution (`modules/execution_module.py` + `execution_harness.py`)
Candidate code + tests written to a temp dir; `python -I harness.py <dir> <entrypoint> <per_test_timeout>` run via
subprocess with `RLIMIT_AS` 256 MB, CPU limit, `RLIMIT_NPROC`, minimal env, total timeout 30 s, per-test `SIGALRM`
5 s. Harness `exec`s the file, calls `entrypoint(*args)` per test, deep-compares (tuples→lists), emits JSON
`{results:[{id,name,kind,passed,expected,actual,error}], load_error}`. Network isolation (Docker) is a planned
upgrade; swap `_run_subprocess` without touching callers.

Test visibility: PUBLIC full details to candidate; DEBUG shown after injection; HIDDEN only at final submission.

### Scoring (`modules/scoring_module.py`, called in `candidate_service._finalize`)
Rubric weights come from `challenge.rubric_weights` (default 40/10/30/20). Each component returns
`{score, max, items:[{criterion, earned, max, evidence}]}`; all stored in `scores.explanation` plus `meta`
(auto_submitted, final test counts, tokens, prompts, rubric).

| Component | Method |
|---|---|
| **Prompt Quality (40)** | Per prompt heuristics 0–1: clarity (verb, function name, language), io_constraints, edge_cases (or references failing tests), conciseness (word count bands), hygiene (−0.6 duplicate, −0.4 pasted context). Weights .25/.25/.20/.20/.10, averaged over prompts. Optional LLM judge (`prompt_judge`, one call at submit, only when Azure configured) blended 60/40 per criterion. |
| **Prompt Improvement (10)** | Over BUILD prompts followed by a run: 60% share of refinements that raised public pass-rate, 20% share that mention tests/expected/errors, 20% convergence (all-pass by prompt ≤3 → full, ≤5 → half), −10% per regression (max 2). Single prompt that passes everything → full 10 ("first-time right"). |
| **Test Cases (30)** | On final code: public ratio × 10 + hidden ratio × 20. |
| **Debug Test Cases (20)** | 0 if bug never injected. Else 60% × debug pass ratio + efficiency (scaled by ratio): time to fix ≤5 min 20%, ≤10 15%, ≤15 10%, else 5%; debug-phase tokens ≤1,500 10%, ≤3,000 5%; changed lines vs buggy code ≤3 10%, ≤10 5%. |

Integrity events never change scores automatically; they are shown to evaluators as flags.

### Excel export (`modules/report_module.py`) — sheets
Scorecards · Score Explanations · Prompt Log · Token Analytics (used, budget %, naive, saved %, cost, efficiency =
score per 1k tokens) · Integrity · Summary.

---

## 9. Seed data (`services/seed_service.py`, runs when `users` is empty)

| Item | Values |
|---|---|
| Super Admin | `super@hexaware.com` / `Hexaware@123` |
| Org TCS | MANAGED · 30k tokens/session · 120 min · 5M/month · 500 candidates · admin `admin@tcs.com` / `Tcs@12345` (Meera Krishnan) |
| Org CTS | BYOM · 20k · 90 min · 2M/month · 200 · admin `admin@cts.com` / `Cts@12345` (Arjun Rao) |
| Platform AI connection | "Hexaware AI - <deployment>" from env |
| Challenges (validated & published) | **Merge Intervals** (`merge_intervals`, bug: sort removed → unsorted inputs fail), **Valid Parentheses** (`is_valid`, bug: `return True` instead of `return not stack`), **Top-K Frequent Words** (`top_k_words`, bug: ties not alphabetical). Each: 5 PUBLIC, 4–6 HIDDEN, 3 DEBUG; public tests chosen so the buggy code still passes them. |
| Assignments | TCS: all three; CTS: Valid Parentheses, Top-K |
| Assessments | "TCS Python Hiring Drive - Dec 2026" (Merge Intervals, 90 min, 20k, FULL visibility); "CTS Graduate Assessment - Batch A" (Valid Parentheses, 60 min, 15k, SCORE_ONLY). Windows: now−1h → now+30d |
| Invitations (fixed token + access code) | TCS: `demo-tcs-asha`/`ASHA-2026` (asha.nair@example.com), `demo-tcs-rahul`/`RAHUL-2026` (rahul.verma@…), `demo-tcs-devika`/`DEVIKA-2026` (devika.menon@…); CTS: `demo-cts-priya`/`PRIYA-2026` (priya.s@…), `demo-cts-karthik`/`KARTHIK-2026` (karthik.r@…) |

To reseed: stop the app, delete `backend/data/app.db*`, start again.

---

## 10. Verified behaviour (API smoke tests run 2026-11-27)

- Super admin login; org list with entitlements; 3 challenges PUBLISHED & validated; AI connection test (mock) OK;
  creating an org above platform policy → 422.
- TCS login; limits; library 3 assigned / 0 own; clone → "Merge Intervals (Meera copy)"; assessment with 40k budget →
  422 with plan message; invitations listed with links; new invitation created.
- Isolation: TCS → CTS assessment 404; org admin → `/platform/orgs` 403.
- Candidate (TCS): start; prompt (mock) 259 in / 121 out; apply; run 5/5 → bug injected, debug 0/3, notice lists
  failing tests; duplicate prompt → hints H3,H5; debug prompt; run public 5/5 debug 3/3; integrity event; submit →
  **87.1/100** with evidence (PQ 27.1, PI 10, TC 30, DT 20); prompt after submit → 409.
- Candidate (CTS, BYOM, SCORE_ONLY): manual fix path → 91.9, result shows total only; platform analytics shows
  TCS managed tokens vs CTS byom tokens.
- Results table, replay timeline (13 events), override → total 95, Excel 10 KB valid, org/platform analytics.
- Frontend: `eslint` clean, `vite build` ok; `./start.sh` serves SPA + API on :8000.

Not yet verified: clicking through the UI in a real browser (no browser available in the build session).

---

## 11. Conventions for future work

- Follow the backend layering strictly (see §3). Put shared helpers in `modules/` only if feature-agnostic and named
  clearly; never import another feature's private db_operations from a service without agreeing an interface.
- Every new tenant table gets `org_id`; every org/candidate query filters by it.
- New LLM use → add a template to `PROMPTS`, call `ai_module.generate(purpose, system, messages, max_out, meta)`,
  write a `TokenLedger` row with a new `purpose` value.
- Frontend: reuse `components/ui/ui.jsx` primitives and brand tokens; keep headings ≤ weight 600; icons
  `lucide-react` with `strokeWidth={1.5}`. API calls go through `services/api.js` (`scope: 'candidate'` for
  candidate endpoints).
- Motion: no hard cuts. Shared keyframes (`fade-in/up/down`, `pop-in/out`, `pulse`) and `.page-enter` live in `styles/index.css`;
  routes fade in inside a keyed wrapper so header/sidebar stay still; `Modal` stays mounted ~220ms to fade out;
  `.loading` text only appears after 300ms; theme switch adds `.theme-anim` to <html> for a 450ms colour cross-fade;
  everything respects `prefers-reduced-motion`. Animate layout via grid tracks written as `minmax(<px>, <n>fr)`
  (see `pages/Candidate/panelLayout.js`) so the browser can interpolate them.
- Theming: never hard-code colours in components. Use the semantic tokens in `styles/index.css` (`--bg --surface --surface-alt --card
  --input-bg --text --text-muted --text-subtle --accent --accent-solid --border --danger --success-text --warning-text --code-bg
  --chart-1 --page-bg`); dark values live in `:root[data-theme='dark']`. `<Logo>` switches blue/white automatically.
- Dates: backend stores naive UTC; frontend `formatDate` appends `Z` when missing.
- Secrets only in `backend/.env` (gitignored). `.env.example` must contain placeholders only.

---

## 12. Known gaps & agreed next steps (in the user's preferred order: one step at a time)

1. **Five synthetic candidates with scorecards** (demo requirement): seed script that replays scripted prompt
   histories (personas: precise, verbose paster, prompt spammer, weak debugger, vague) through the real pipeline using
   recorded LLM fixtures via MockProvider, so scores are computed, not hard-coded.
2. **Monaco editor** in the workspace (currently a textarea with gutter).
3. **Per-purpose model configuration** (cheap model for candidate chat, stronger for judge/validation) — still one key.
4. **BYOM UI**: org settings page to enter endpoint/deployment/key (encrypt with `APP_ENCRYPTION_KEY`, store in
   `ai_connections` with owner ORG), gateway resolves connection per org.
5. **Docker sandbox** (`--network none`, memory/CPU limits) replacing the subprocess runner; optional queue (BullMQ/RQ).
6. **Live monitor** for org admins (WebSocket/SSE: phase, time left, tokens) and server push for the candidate meter.
7. LLM-generated rolling summaries (currently deterministic template), prompt-compression suggestions.
8. Hash invitation tokens; email delivery; password reset; audit log UI for super admin; platform-side editing of
   policy via UI (currently `config.yaml`).
9. Mutation-based bug injection on the candidate's own code (strategy 2) with fallback to predefined bug.

---

## 13. Quick start for a new developer / AI session

```bash
cd Codebase
cp backend/.env.example backend/.env   # then fill JWT_SECRET, APP_ENCRYPTION_KEY, Azure values
./start.sh            # http://localhost:8000 (UI + API)
./stop.sh
```
Demo path for a conversation: login as `super@hexaware.com` → check AI connection → `/platform/challenges`; login as
`admin@tcs.com` → assessments → open `/?invite=demo-tcs-asha` in a private window → sign in with `asha.nair@example.com` / `ASHA-2026` → run the candidate flow →
back in TCS results → replay → export Excel.

## Update: debug round, sandbox, review, autosave

- **Debug round has no coding AI.** `candidate_service.prompt()` returns 403 in `PHASE_DEBUG`; the workspace shows a locked card (the separate Platform-help chat stays available). Debug score = tests 60% + time-to-fix 25% + size-of-fix 15% (no token criterion).
- **Isolated execution** (`modules/sandbox_module.py`, `modules/execution_worker.py`): the sandbox receives test *inputs* only; expected answers are compared server-side. `EXEC_SANDBOX=auto|docker|process` (`docker` fails closed). Process mode = rlimits + audit-hook policy; Docker mode = `--network none`, read-only FS, caps dropped, non-root. Admin status: `GET /api/platform/sandbox`. Tests: `cd backend && .venv/bin/python -m unittest tests.test_sandbox_isolation`.
- **Evaluator review**: `PUT /api/org/sessions/{id}/review` (`ADVANCE|HOLD|REJECT` + notes), stored on `scores` (`review_decision`, `review_notes`, `reviewed_at`), shown in replay, results table and Excel export. Score overrides remain separate (`PATCH .../score`).
- **Autosave**: 2 s debounce, flush on tab hide / page close (`keepalive`), Saved / Saving / Offline indicator. Time warnings at 10 / 5 / 1 min; the server enforces the deadline and auto-submits.
- Excel export handles both score shapes (single challenge, and `{"challenges": [...]}` for multi-challenge sessions).
