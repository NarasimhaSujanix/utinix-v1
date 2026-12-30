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
| `keystone up\|down\|status\|logs` | the LAN proxy, then dev Keycloak (`utinix-keycloak`): realm, client, test users per group |
| `lan up\|down\|status\|logs` | `utinix-lan-proxy`: HTTPS on the office LAN for the chat and admin UIs, the API and sign-in |
| `keystone login USER` | sign in through the real login page and show `/api/v1/me` |
| `chat ask [--as USER] TEXT` | ask as a test user through the real chat endpoint |
| `lens jobs [--limit N]` | recent ingestion jobs: state, attempts, chunks, failure code |
| `logs NAME [N]` | last N lines of any of the above |
| `check` | lint, types, import walls, tests, memory budget, Pulse configs |

`stop` only stops a process whose command line matches what it expects (`utinix-api`,
`console.py`); anything else on the port is left alone. Logs of the API and console started
here are in `$XDG_RUNTIME_DIR/utinix-cli/`; model logs in `$XDG_RUNTIME_DIR/utinix-forge/`. Both are
lost on a reboot; the API and the Lens worker also write JSON logs to `~/.local/state/utinix/logs`,
which Pulse ships to Loki (Grafana, Explore, `{service="utinix-api"}`).

Dev secrets and state (database and Keycloak passwords, the API's HMAC key, the title manifest)
are in `~/.local/state/utinix-dev`, so they survive a reboot together with the database volumes.
A checkout from before #95 kept them on tmpfs; the first command run after updating moves them.

## Adding documents (Lens, dev only)

`lens add` stores the file under `~/.local/share/utinix/objects` (recorded in
`storage.stored_object`) and queues it through `POST /admin/v1/ingestions` as a knowledge
owner (`--as knowledge-owner` by default with Keycloak up, else the dev user). The worker claims the job, extracts, masks identifiers, chunks, embeds with
bge-m3 and publishes a new version of the document family. Who may read the chunks is the
collection's `default_audience`. A file added again to the same `--family` with new content
supersedes the old version; the same file twice is a no-op, unless the pipeline now cuts it into
other passages, which then replace the stored ones. Bad files are quarantined with a
typed reason (`lens jobs`, `GET /admin/v1/ingestions/quarantine`). Masking is Shield's document
view: identifiers are masked, a document's names are kept. There is no PDF or Word extractor yet.

## Signing in (Keystone, dev only)

`keystone up` starts the LAN proxy and Keycloak (127.0.0.1:18080, shown to browsers as
`https://<LAN IP>:18443`) and builds realm `utinix`: the directory groups
from the dev database, a confidential client `utinix-api` that must use PKCE, and five synthetic
test users (`keystone status` lists them with their groups). After `chat restart` the API signs
people in through Keycloak and keeps the session server-side; without Keycloak it falls back to
the fixed dev user. In a browser on this machine, open
`http://127.0.0.1:8000/auth/login?return_to=/api/v1/me`.
From the terminal, `chat ask --as hr-staff ...` and `lens add --as knowledge-owner ...` sign in
by filling the same login form. Passwords are random, in `~/.local/state/utinix-dev`; the
Keycloak admin console is `https://<LAN IP>:18443/admin` (user `admin`).

## From another machine on the office LAN (dev only)

`lan up` (also run by `keystone up`) starts `utinix-lan-proxy`, Caddy on the host network, with
a certificate for the Spark's LAN IP from Caddy's own local CA. `lan status` prints the URLs:

| URL | What |
|---|---|
| `https://<LAN IP>:5443` | chat UI; `/api` and `/auth` go to the API |
| `https://<LAN IP>:5444` | admin UI; `/admin/v1`, `/api` and `/auth` go to the API |
| `https://<LAN IP>:8443` | the API |
| `https://<LAN IP>:18443` | Keycloak's login page |
| `http://<LAN IP>:18889/utinix-dev-ca.crt` | the CA certificate to trust |

HTTPS is needed because the session cookies are `Secure`; on plain http to a LAN address a
browser drops them and sign-in fails. Install the CA certificate once (system or browser trust
store) or accept the warning; service workers (the admin console's mocks) need the CA trusted.
To sign in, open `/auth/login?return_to=/` on the UI's own origin: Keystone sends the browser
back to the origin it started from (`UTINIX_OIDC_REDIRECT_URI` lists one callback per origin).
To work on a UI from your own machine, run its Vite dev server there (`localhost:5173` chat,
`localhost:5174` admin) and proxy the API paths to the Spark with the forwarded host kept:
`{ target: "https://<LAN IP>:8443", changeOrigin: true, secure: false, xfwd: true }` for `/api`,
`/auth` (and `/admin/v1` for admin). Open `http://localhost:5174/auth/login?return_to=/`: the
sign-in comes back to your localhost, where browsers accept the `Secure` cookies.
Databases, model servers and the ops console are not exposed. The CA's key stays in
`~/.local/share/utinix/lan-proxy/data` (mode 600); set `UTINIX_LAN_HOST` if the IP changes.

## Ports

| Port | Service | Reach |
|---|---|---|
| 18000 / 18001 / 18002 | reason, embed, rerank (vLLM) | this machine |
| 8000 | utinix-api | this machine |
| 18080 | Keycloak (dev sign-in) | this machine (LAN through 18443) |
| 5443 / 5444 / 8443 / 18443 | chat UI / admin UI / API / Keycloak over HTTPS (`lan up`) | office LAN |
| 18889 | the LAN proxy's CA certificate (`lan up`) | office LAN |
| 19464 / 19465 | API metrics / bench metrics (during smoke only) | this machine |
| 19467 / 19468 | Lens worker metrics / scan worker metrics | this machine |
| 13000 | Grafana | office LAN, view only |
| 19090 / 19093 | Prometheus / Alertmanager | this machine |
| 13100 / 13200 | Loki / Tempo | this machine |
| 13133 / 14317 / 14318 | collector health / OTLP gRPC / OTLP HTTP | this machine |
| 19100 | node-exporter | this machine |
| 13080 | this console | this machine |
