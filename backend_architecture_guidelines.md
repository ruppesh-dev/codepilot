# Backend Architecture & AI Contribution Guidelines

> **Purpose:** This document defines the shared backend folder
> structure, responsibilities, dependency rules, and implementation
> conventions for every developer and AI coding assistant working on
> this project.
>
> **Instruction to AI tools:** Read and follow this document before
> creating, modifying, or moving backend code. Preserve the architecture
> and naming conventions. Do not introduce a different structure or
> bypass the dependency rules without explicit approval from the team.

## 1. Core architecture

The backend is organized by feature. Each feature should have
corresponding files in the relevant architectural layers.

The standard request flow is:

``` text
Frontend
   |
   v
routers/a_router.py
   |
   v
services/a_service.py
   |                 \
   v                  v
modules/a_module.py   db_operations/a_db_operations.py
   |
   v
schemas/ (shared request/response data contracts, where applicable)
```

The router receives and validates the incoming request, then delegates
the work to its matching service. The service contains the feature's
business logic and coordinates the feature's modules and database
operations.

**Important:** The service is the main business-logic and orchestration
layer. Routers must not contain business logic or database queries.

## 2. Required folder structure

Use the following as the baseline structure. Add feature files as
needed, but keep each file in its designated layer.

``` text
backend/
├── routers/
│   ├── __init__.py
│   ├── a_router.py
│   ├── b_router.py
│   └── ...
│
├── services/
│   ├── __init__.py
│   ├── a_service.py
│   ├── b_service.py
│   └── ...
│
├── modules/
│   ├── __init__.py
│   ├── a_module.py
│   ├── b_module.py
│   └── ...
│
├── db_operations/
│   ├── __init__.py
│   ├── a_db_operations.py
│   ├── b_db_operations.py
│   └── ...
│
├── schemas/
│   ├── __init__.py
│   ├── a_schema.py
│   ├── b_schema.py
│   └── ...
│
├── config/
│   ├── __init__.py
│   ├── config.yaml
│   └── logger_config.py
│
├── logger/
│   └── (date-stamped application log files)
│
├── .env
├── .env.example
├── .gitignore
└── requirements.txt
```

The names above are examples. Replace `a` and `b` with meaningful
feature names, such as `user`, `auth`, `payment`, or `report`.

## 3. Responsibilities of each layer

### 3.1 `routers/` --- API entry points

Example: `routers/a_router.py`

Responsibilities:

-   Define the API endpoints for feature A.
-   Receive input from the frontend.
-   Validate and parse request data using the appropriate schema.
-   Call the matching service, such as `a_service`.
-   Return the service result using the appropriate response schema and
    HTTP status.
-   Handle HTTP-level concerns and translate expected application errors
    into suitable HTTP responses.

Rules:

-   A router must call its matching service.
-   A router must not contain business logic.
-   A router must not execute database queries or call
    database-operation files directly.
-   A router must not call feature modules directly.
-   Keep endpoint functions small and focused.

### 3.2 `services/` --- business logic and orchestration

Example: `services/a_service.py`

Responsibilities:

-   Implement the business rules for feature A.
-   Coordinate the steps required to complete a feature.
-   Call the corresponding feature modules when reusable/core processing
    is needed.
-   Call the corresponding database-operation functions when data must
    be read or changed.
-   Apply validations and business-level decisions that go beyond basic
    request-shape validation.
-   Return a result in a form suitable for the router.

Rules:

-   `a_service.py` may call `a_module.py`.
-   `a_service.py` may call `a_db_operations.py`.
-   A service should use only the modules and database operations
    belonging to its feature unless a shared dependency has been
    explicitly approved.
-   A service must not define API routes.
-   A service must not contain raw SQL or database-session query
    implementation; put database interaction in `db_operations/`.
-   Do not make one feature's service depend directly on another
    feature's private implementation. If cross-feature functionality is
    needed, agree on a shared service/interface first.

### 3.3 `modules/` --- core feature functionality

Example: `modules/a_module.py`

Responsibilities:

-   Hold the core processing or reusable functionality required by
    feature A.
-   Encapsulate focused operations that the service coordinates.
-   Keep code modular, testable, and independent of HTTP request
    handling.

Rules:

-   Modules must not define API endpoints.
-   Modules must not access the database directly; database access
    belongs in `db_operations/`.
-   Modules must not depend on routers.
-   Keep feature-specific functionality in its matching module file.
-   If functionality is genuinely shared by multiple features, propose a
    clearly named shared module rather than importing another feature's
    private module.

### 3.4 `db_operations/` --- database access

Example: `db_operations/a_db_operations.py`

Responsibilities:

-   Contain database queries and database interaction for feature A.
-   Create, read, update, and delete feature A's records as required.
-   Encapsulate database-specific implementation so services do not need
    to know query details.

Rules:

-   Database queries and database-session operations must live here.
-   `a_service.py` may call `a_db_operations.py`.
-   Routers and modules must not call database operations directly.
-   Database-operation functions should perform data-access tasks, not
    business orchestration.
-   Use parameterized queries or the project's approved ORM/query
    mechanism. Never build unsafe SQL through string concatenation.
-   Keep transaction and session handling consistent with the project's
    chosen database framework.

### 3.5 `schemas/` --- request and response contracts

Responsibilities:

-   Define request schemas, response schemas, and other data contracts.
-   Keep API input/output structures consistent and explicit.
-   Reuse schemas where appropriate rather than duplicating equivalent
    definitions.

Rules:

-   Use clear names, for example `ARequest`, `AResponse`, or the
    project's established naming convention.
-   Keep schemas focused on data shape and validation.
-   Do not put business workflows or database queries in schema files.
-   Routers should use schemas to validate incoming data and shape
    outgoing responses.

## 4. Dependency and import rules

The following rules are mandatory. A feature's service is the
orchestration point for that feature.

  -----------------------------------------------------------------------
  Caller                              Allowed dependencies
  ----------------------------------- -----------------------------------
  `a_router.py`                       `a_service.py`, relevant schemas

  `a_service.py`                      `a_module.py`,
                                      `a_db_operations.py`, relevant
                                      schemas and approved shared
                                      utilities

  `a_module.py`                       Approved shared utilities and
                                      libraries; no router or direct DB
                                      access

  `a_db_operations.py`                Database connection/session
                                      configuration and database
                                      libraries

  Schema files                        Schema/validation libraries and
                                      approved shared types
  -----------------------------------------------------------------------

**Do not bypass the layers.** For example:

-   Not allowed: `a_router.py` → `a_db_operations.py`
-   Not allowed: `a_router.py` → `a_module.py`
-   Not allowed: `a_module.py` → `a_db_operations.py`
-   Not allowed: `a_db_operations.py` → `a_service.py`
-   Not allowed: feature A importing feature B's private module or DB
    operations without an agreed shared interface

If a dependency does not fit this table, do not silently add it. Explain
why it is needed and request team approval.

## 5. Configuration and environment variables

Configuration files live in `config/`.

### `config/config.yaml`

-   Store non-secret application configuration and references to
    environment-variable names.
-   Use it to define which environment variables the application should
    read.
-   Do **not** place passwords, API keys, tokens, connection strings, or
    other secrets directly in YAML.

Example:

``` yaml
app:
  name: backend
  environment: ${APP_ENV}

database:
  host: ${DB_HOST}
  port: ${DB_PORT}
  name: ${DB_NAME}
  username: ${DB_USERNAME}
  password: ${DB_PASSWORD}

logging:
  level: ${LOG_LEVEL}
  directory: logger
  retention_days: 30
```

The application should load the `.env` file through the project's
approved environment-loading library, resolve the references, and expose
validated settings through a central configuration loader. The YAML
placeholder syntax above is illustrative; implement interpolation
explicitly using the selected YAML/configuration library rather than
assuming YAML resolves environment variables automatically.

### `.env` and `.env.example`

-   `.env` contains local environment values and secrets.
-   `.env` must be excluded from version control.
-   `.env.example` documents the required variable names with safe
    placeholder values only.
-   Never commit real credentials.
-   If a required environment variable is missing, fail clearly during
    application startup rather than silently using an unsafe default.

## 6. Centralized logging

All logger-generation and logging-configuration code must be maintained
in:

``` text
config/logger_config.py
```

All generated application log files must be stored in:

``` text
logger/
```

Rules:

1.  Create and configure loggers centrally through
    `config/logger_config.py`.
2.  Other files must obtain and use the configured logger; they must not
    create their own unrelated file handlers.
3.  Use a time-based rotating file handler.
4.  Use a date/time-based log filename format, for example
    `backend_YYYY-MM-DD.log`.
5.  Retain log files for **30 days** and automatically remove older
    rotated files.
6.  Use a consistent log format containing at least timestamp, log
    level, logger name, and message.
7.  Configure the logging level through application
    configuration/environment variables.
8.  Avoid logging passwords, access tokens, API keys, personal data, or
    other secrets.
9.  Prevent duplicate handlers when the logger configuration function is
    called more than once.
10. Ensure the `logger/` directory exists before writing log files.

Use Python's `logging.handlers.TimedRotatingFileHandler` (or an approved
equivalent) with daily rotation and a 30-day backup/retention policy.
Set the filename suffix so rotated files use the agreed date format.
Confirm that the handler's rollover and cleanup behavior matches the
required 30-day retention.

Example usage from another file:

``` python
import logging

logger = logging.getLogger(__name__)

logger.info("Feature A request received")
```

The application startup path should initialize the centralized logging
configuration before feature code starts handling requests. Do not
configure a new file handler in every router, service, module, or
DB-operation file.

## 7. Naming conventions

-   Use `snake_case` for Python files, functions, and variables.
-   Use descriptive feature names instead of generic names in production
    code.
-   Keep corresponding feature names consistent across layers.

Example:

``` text
routers/user_router.py
services/user_service.py
modules/user_module.py
db_operations/user_db_operations.py
schemas/user_schema.py
```

Use clear function names such as `create_user`, `get_user_by_id`, and
`process_user_request`. Avoid vague names such as `run`, `do_task`, or
`handle_data` unless their meaning is clear from context.

## 8. Standard feature implementation flow

For a new feature named `A`:

1.  Define the request and response contracts in `schemas/`.
2.  Add the API endpoint in `routers/a_router.py`.
3.  Add the business workflow in `services/a_service.py`.
4.  Add core processing in `modules/a_module.py` if required.
5.  Add database queries in `db_operations/a_db_operations.py` if
    required.
6.  Connect the router to the service.
7.  Add logging using the centralized logger.
8.  Add or update tests for the router, service, module, and database
    operations as applicable.
9.  Verify that imports follow the dependency rules in this document.

A feature does not need empty placeholder files for layers it does not
use. Keep the architecture consistent without creating unnecessary code.

## 9. Instructions for AI coding assistants

Every AI tool contributing to this repository must:

-   Read this document before making backend changes.
-   Follow the specified folder structure and layer responsibilities.
-   Put each new file in the correct folder.
-   Keep feature naming consistent across routers, services, modules, DB
    operations, and schemas.
-   Keep routers thin and put business logic in services.
-   Put database queries only in `db_operations/`.
-   Keep core feature processing in `modules/`.
-   Use the centralized configuration and logger setup.
-   Read secrets from environment variables; never hardcode or expose
    credentials.
-   Avoid unnecessary dependencies, duplicate implementations, and
    unrelated refactoring.
-   Preserve existing project conventions where this document does not
    specify a choice.
-   If a requested change conflicts with these rules, explain the
    conflict and ask for clarification instead of silently changing the
    architecture.
-   At the end of a change, summarize files created/modified and
    identify any architecture rule that could not be followed.

## 10. Definition of done

A backend change is ready for review when:

-   [ ] Files are in the correct architectural folders.
-   [ ] Router → matching service flow is followed.
-   [ ] Business logic is in the service layer.
-   [ ] Core feature processing is in the modules layer.
-   [ ] Database queries are in the DB operations layer.
-   [ ] Request and response contracts use the schemas layer where
    applicable.
-   [ ] Logging uses the centralized logger configuration.
-   [ ] Secrets are loaded from environment variables and are not
    committed.
-   [ ] Imports respect the dependency rules.
-   [ ] Relevant tests pass.

------------------------------------------------------------------------

**This document is the shared backend architecture standard. All
developers and AI coding assistants should use it as the source of truth
for backend structure and implementation boundaries.**
