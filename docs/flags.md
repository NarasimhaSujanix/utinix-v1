# Feature flags

Every flag that changes what ships is listed here with an owner and an expiry (definition of
done, item 9). A flag is removed by its removal condition or by its expiry, whichever is first.

| Flag | Default | Owner | Expiry | Removal condition |
|---|---|---|---|---|
| `UTINIX_LENS_DOCLING` | off | Narasimha | 2027-03-31 | when OCR lands or by the expiry, whichever is first; on Spark A only after a budget-sheet entry |
| `UTINIX_LENS_OCR` | off | Narasimha | 2027-03-31 | when the OCR models have a budget-sheet entry and run on Spark A, or by the expiry |
| `VITE_FEATURE_SIGN_IN_LAYOUT` | off | Ajith | 2027-03-31 | when a lead approves the split layout (it then becomes the only one), or by the expiry (the split layout is removed) |
| `VITE_GATEWAY_LIVE` | off | Dasharatha | 2027-03-31 | when the admin console runs with mocks off on Spark A, or by the expiry |
| `VITE_GUARDRAILS_LIVE` | off | Karthick | 2027-03-31 | when the admin console runs with mocks off on Spark A, or by the expiry |

`UTINIX_LENS_OCR` (`on` or `off`) makes the Lens worker read scanned pages and pictures through
the OCR service at `UTINIX_OCR_URL` (required when on). Off, a scan is refused as `needs_ocr`. The
worker reads it once, at start-up; any other value stops it. See
[deploy/lens/README.md](../deploy/lens/README.md).

`UTINIX_LENS_DOCLING` (`on` or `off`) makes the Lens worker parse PDF, DOCX and PPTX with Docling
in a sandboxed child process. Turning it on also needs `UTINIX_DOCLING_ARTIFACTS`, the folder of
model weights. The worker reads both once, at start-up; any value other than `on` or `off`
stops it. See `backend/src/utinix_server/parser_registry.py` and
[ADR 0031](adr/0031-docling-parser-licences.md).

`VITE_FEATURE_SIGN_IN_LAYOUT` (`1` turns it on) shows the chat app's sign-in and signed-out pages,
and the admin console's sign-in screens, in the split layout, with a picture on the left. Off, they
keep the centred card. Each app reads it when it is built or its dev server starts, so changing it
needs a new build or a restart. See `web/chat/src/config.ts`, `web/chat/src/layouts/AuthLayout.tsx`,
`web/admin/src/config/capabilities.ts` and `web/admin/src/session/SessionGate.tsx`.

`VITE_GATEWAY_LIVE` and `VITE_GUARDRAILS_LIVE` (`1` turns each on) matter only while the admin
console's mock API is on, as on the Spark A dev server. `VITE_GATEWAY_LIVE` reads the AI gateway
pages from the real API; `VITE_GUARDRAILS_LIVE` reads the Personal data and Topic rails pages from
Shield's real routes, with their "Add custom pattern" and "Edit" controls hidden until four-eyes
ChangeRequests are stored (I-9). Every other page keeps its demo data. With mocks off they do
nothing: live pages always read the API. Read when the dev server starts or the console is built.
See `web/admin/vite.config.ts` and `web/admin/src/config/capabilities.ts`.
