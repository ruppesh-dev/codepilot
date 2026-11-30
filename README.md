# CodePilot

AI-assisted coding assessment platform. Candidates solve challenges with an integrated coding AI, run tests, debug an injected regression, and are scored on outcomes and prompt quality.

```
backend/     Python · FastAPI · SQLAlchemy
frontend/    React · Vite
start.sh     Build UI + serve app on one port (:8000)
stop.sh      Stop the app
```

<p align="center">
  <img src="docs/screenshots/01-landing-light.png" alt="CodePilot landing page (light)" width="800" />
</p>

## Demo

**Video:** [Watch on YouTube](https://www.youtube.com/watch?v=zr_Z6-nch4E)

## Run

Requires **Python 3.12** and **Node ≥ 20** (nvm Node 20 is picked up automatically if present).

```bash
./start.sh    # http://localhost:8000  (UI + API)
./stop.sh
```

First run creates `backend/.venv`, installs dependencies, copies `backend/.env.example` → `backend/.env`, creates SQLite (`backend/data/app.db`), and seeds demo data.

### AI (optional)

Edit `backend/.env`:

```
AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_DEPLOYMENT=gpt-5.3-codex
AZURE_OPENAI_API_VERSION=
AZURE_OPENAI_API_MODE=responses
```

Without a key, a mock provider keeps the flow runnable offline.

API docs: `http://localhost:8000/api/docs`

## Personas

| Persona | Login | Portal |
|---|---|---|
| Super Admin | `super@hexaware.com` / `Hexaware@123` | `/org-login` → `/platform` |
| Org Admin (managed AI) | `admin@tcs.com` / `Tcs@12345` | `/org-login` → `/org` |
| Org Admin (BYOM) | `admin@cts.com` / `Cts@12345` | `/org-login` → `/org` |
| Candidate | email + access code (see below) | `/` → Get started → `/login` |

**Candidate demo logins** (email / access code):

- TCS: `asha.nair@example.com` / `ASHA-2026`, `rahul.verma@example.com` / `RAHUL-2026`, `devika.menon@example.com` / `DEVIKA-2026`
- CTS: `priya.s@example.com` / `PRIYA-2026`, `karthik.r@example.com` / `KARTHIK-2026`

Invite links look like `http://localhost:8000/?invite=<token>` (e.g. `/?invite=demo-tcs-asha`).

## Features

- **Super Admin** — organisations, entitlements, platform challenge library, assign challenges to orgs, AI connection, analytics
- **Org Admin** — assessments, candidate invites / Excel batch upload, results & replay, optional private challenges (clone / author / validate / publish), managed AI or BYOM
- **Candidate** — timed multi-challenge workspace, language choice when challenge is `any` (Python / JavaScript / Java), Coding AI + Platform help, public tests, custom input, debug round after bug injection, explainable score
- **Challenges** — shared problem statement + tests; per-language starters / solutions / bugs when language is Any; Validate + Fix with AI / fix chat before publish
- **Proctoring** — webcam / mic checks with warnings; scoring across prompt quality, prompt improvement, test cases, and debug

## Screenshots

<table>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/02-landing-dark.png" alt="Landing page (dark)" />
      <p align="center"><sub>Landing — dark mode</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/03-candidate-signin.png" alt="Candidate sign-in" />
      <p align="center"><sub>Candidate sign-in</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/05-workspace-challenge.png" alt="Candidate workspace" />
      <p align="center"><sub>Candidate workspace</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/04-workspace-debug-round.png" alt="Debug round" />
      <p align="center"><sub>Build complete → debug round</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/07-super-admin-organizations.png" alt="Organizations" />
      <p align="center"><sub>Super Admin — organizations</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/06-super-admin-ai-analytics.png" alt="AI analytics" />
      <p align="center"><sub>Super Admin — AI analytics</sub></p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/screenshots/08-challenge-ai-author.png" alt="AI challenge authoring" />
      <p align="center"><sub>AI challenge authoring</sub></p>
    </td>
    <td width="50%">
      <img src="docs/screenshots/09-challenge-validation.png" alt="Challenge validation" />
      <p align="center"><sub>Challenge validation passed</sub></p>
    </td>
  </tr>
</table>
