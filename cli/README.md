# cli: one command and one page for the Spark

`cli/utinix` starts, stops and tests the Forge models, the API, Pulse and the console.
`cli/console.py` is the console page and the checks behind `status`, `test` and `ask`.
Owner: Lourdu Raju (Cortex + Forge, Pulse).

```bash
cli/utinix up          # models, Pulse, API, console; about 2 minutes when the models are cold
cli/utinix status      # every port, up or down, with response times; memory against the floor
cli/utinix test        # status + embed, rerank and an answer through the real models
cli/utinix ask "What does a distribution transformer do?"
cli/utinix down        # stop everything
cli/utinix help        # all commands
```

Optional, to type `utinix` from anywhere: `ln -s "$PWD/cli/utinix" ~/.local/bin/utinix`.

## The console page

`cli/utinix console start`, then open **http://127.0.0.1:13080** on the Spark.

- Every service and port, refreshed every 10 seconds, with owner and link.
- Free memory against the 30 GiB floor.
- **Test everything**: embed and rerank go through the Cortex client (as Weave and Lens will
  call them), plus a short answer through the `swift` alias. Rerank fails if it ranks the
  wrong passage first.
- **Ask the model**: pick `reason`, `draft`, `swift` or a candidate (stopped ones are marked);
  the answer streams in with first-word time and tokens per second. The settings come from the
  alias in `deploy/cortex/catalogue.yaml`.
- **Models**: Start or Stop any Forge server, or **Switch to** a candidate (stops the other
  candidates, then starts it). It runs `deploy/cortex/run-local.sh`, so the same memory-floor
  check applies. One action at a time; the output of the last one is shown. Stopping a
  production server asks first, because the API and its aliases fail until it is back.

What it is not: the answers come from the raw model, with no documents and no citations;
grounded answers are Weave's job. Hidden thinking (`draft`) is never shown, as in Cortex.
Nothing typed is logged: the server writes no access log, and questions are not stored.

The page is bound to 127.0.0.1 on purpose. The question box and the model controls have no
login, so it is not opened to the office LAN; the office uses Grafana (view only) for status.
Two guards stop other web pages in the same browser from using it: every request must name
this console's own host (no DNS rebinding), and every POST must carry a token that changes each
time the console starts and only the console's own page knows.

## Commands

| Command | Does |
|---|---|
| `up` / `down` | everything, in order (`down` also stops Pulse) |
| `status` / `test` / `urls` | ports and URLs; `test` adds the model checks |
| `ask [-a NAME] TEXT` | ask from the terminal, streamed (an alias or a candidate name) |
| `bench NAME [--users 1,8,32]` | speed: first word, tok/s per user and in total |
| `compare [NAME ...]` | the same 4 utility questions (one in Hindi) side by side |
| `models up\|down\|restart\|status\|smoke\|check\|logs NAME` | `make forge-*`; `smoke` is the full benchmark |
| `models start\|stop NAME ...` | one server, e.g. a candidate (`gemma-e2b`, `gemma-e4b`, `granite-h-1b`) |
| `pulse up\|down\|status\|check\|alert-test\|logs NAME` | `make pulse-*` and container logs |
| `api start\|stop\|restart\|status\|logs` | `make dev-api` in the background |
| `console start\|stop\|restart\|status\|open\|logs` | this page |
| `lens start\|stop\|restart\|status\|logs` | the Lens worker: queued files become searchable chunks |
| `lens add FILE --collection NAME [--family ID] [--wait] [--as USER]` | store a file and queue it (`.md`, `.txt`, `.html`, `.csv`) |
| `keystone up\|down\|status\|logs` | dev Keycloak (`utinix-keycloak`): realm, client, test users per group |
| `keystone login USER` | sign in through the real login page and show `/api/v1/me` |
| `chat ask [--as USER] TEXT` | ask as a test user through the real chat endpoint |
| `lens jobs [--limit N]` | recent ingestion jobs: state, attempts, chunks, failure code |
| `logs NAME [N]` | last N lines of any of the above |
| `check` | lint, types, import walls, tests, memory budget, Pulse configs |

`stop` only stops a process whose command line matches what it expects (`utinix-api`,
`console.py`); anything else on the port is left alone. Logs of the API and console started
here are in `$XDG_RUNTIME_DIR/utinix-cli/`; model logs in `$XDG_RUNTIME_DIR/utinix-forge/`.

## Adding documents (Lens, dev only)

`lens add` stores the file under `~/.local/share/utinix/objects` (recorded in
`storage.stored_object`) and queues it through `POST /admin/v1/ingestions` as a knowledge
owner (`--as knowledge-owner` by default with Keycloak up, else the dev user). The worker claims the job, extracts, masks identifiers, chunks, embeds with
bge-m3 and publishes a new version of the document family. Who may read the chunks is the
collection's `default_audience`. A file added again to the same `--family` with new content
supersedes the old version; the same file twice is a no-op. Bad files are quarantined with a
typed reason (`lens jobs`, `GET /admin/v1/ingestions/quarantine`). Until Shield lands, masking
is Lens's identifier filter, and there is no PDF or Word extractor yet.

## Signing in (Keystone, dev only)

`keystone up` starts Keycloak on 127.0.0.1:18080 and builds realm `utinix`: the directory groups
from the dev database, a confidential client `utinix-api` that must use PKCE, and five synthetic
test users (`keystone status` lists them with their groups). After `chat restart` the API signs
people in through Keycloak and keeps the session server-side; without Keycloak it falls back to
the fixed dev user. In a browser, open `http://127.0.0.1:8000/auth/login?return_to=/api/v1/me`.
From the terminal, `chat ask --as hr-staff ...` and `lens add --as knowledge-owner ...` sign in
by filling the same login form. Passwords are random, in `$XDG_RUNTIME_DIR/utinix-dev`; the
admin console is `http://127.0.0.1:18080/admin` (user `admin`).

## Ports

| Port | Service | Reach |
|---|---|---|
| 18000 / 18001 / 18002 | reason, embed, rerank (vLLM) | this machine |
| 8000 | utinix-api | this machine |
| 18080 | Keycloak (dev sign-in) | this machine |
| 19464 / 19465 | API metrics / bench metrics (during smoke only) | this machine |
| 13000 | Grafana | office LAN, view only |
| 19090 / 19093 | Prometheus / Alertmanager | this machine |
| 13100 / 13200 | Loki / Tempo | this machine |
| 13133 / 14317 / 14318 | collector health / OTLP gRPC / OTLP HTTP | this machine |
| 19100 | node-exporter | this machine |
| 13080 | this console | this machine |
