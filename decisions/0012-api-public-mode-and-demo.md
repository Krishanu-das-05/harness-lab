# 0012. API modes, live demo and assistant on the public internet
Status: Accepted      Date: 2026-10-27

## Context
The hosted site shows eval results, lets visitors watch a live run, and answers questions
("Ask the Lab"). Public endpoints that call models cost quota, can be abused, and expose a
code-executing harness.

## Decision
- **Two modes** (`HARNESS_API_MODE`): `local` serves everything (replay, docs); `public` is
  read-only plus the demo and the assistant. A static JSON export (`harness export`) of the
  read API lets the UI work with no server at all; every exported file is a real API
  response, so shapes cannot drift.
- **Demo**: visitors pick a task and knob values only; the server fixes prompts, tools and
  the model (Groq `openai/gpt-oss-20b`, free tier). Tasks with execution tools are never
  offered, so no visitor can make the server run model-written code. With `ask_first` the
  visitor is the approver (only the run's owner may answer; no answer in 120 s = deny); their
  decisions are recorded and replay exactly (`RecordedApprover`).
- **Limits**: per-client hourly windows and global daily caps for the demo (3/h, 40/day) and
  the assistant (20/h, 200/day); at most 2 concurrent demo runs. Clients are identified by a
  salted hash of the address (raw IPs are never stored); behind a proxy only the configured
  trusted header is used.
- **Assistant**: Groq `openai/gpt-oss-120b`, read-only tools over the run log and ADRs, max 5
  turns, tool output truncated, cites only run ids that exist. Tool results are declared
  untrusted (task fixtures contain prompt injections). Its prompt lives outside `prompts/`.
- **Hardening**: strict input validation (path/query patterns, Pydantic bodies with
  `extra="forbid"` and length caps), path traversal checks on task files, generic 500s
  without internals, `nosniff`/`no-referrer`/`DENY`/`default-src 'none'` headers, CORS
  allowlist without credentials, no docs in public mode, no header logging, uvicorn access
  log off.

## Alternatives
- Visitor-written prompts or tasks: unbounded abuse and injection surface.
- Demo on OpenRouter: would spend the eval's 50/day quota.

## Consequences
- \+ Public surface is small and cannot execute code or spend eval quota.
- − In-process limits reset on restart and assume a single instance.
- − The demo model differs from the eval model; demo runs are labelled `origin=demo` and
  never mixed into eval results.

## Evidence
`tests/test_api.py` (validation, traversal, modes, limits, owner-only approvals, timeout
deny, replay of human decisions, assistant citations, export).

## Revisit when
More than one API instance is needed (move limits to the database) or execution tasks are
wanted in the demo (needs per-run container isolation).
