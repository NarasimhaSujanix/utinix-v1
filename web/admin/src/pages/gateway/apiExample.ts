// Code shown in the "How an app calls Utinix" box on Apps & keys. Static examples; the key itself
// is never shown, only the name of the environment variable that holds it.
export type ApiLang = "curl" | "python" | "js" | "java";
export type ApiBoxMode = "model" | "assistant" | "embed";

const HOST = "https://ai.discom.local";
const K = "UTINIX_KEY";

const MODEL: Record<ApiLang, [string, string]> = {
  curl: ["Shell", `curl ${HOST}/v1/chat/completions \\
  -H "Authorization: Bearer $${K}" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "general",
    "messages": [
      {"role": "system", "content": "You help billing staff. Be brief."},
      {"role": "user", "content": "Summarise this complaint in two lines: Consumer 1100234567 says the October bill is ₹4,210, about three times usual, after the meter was changed."}
    ]
  }'`],
  python: ["Python", `# Works with the standard OpenAI library: only the address and key change
import os
from openai import OpenAI

client = OpenAI(base_url="${HOST}/v1",
                api_key=os.environ["${K}"])

reply = client.chat.completions.create(
    model="general",
    messages=[
        {"role": "system", "content": "You help billing staff. Be brief."},
        {"role": "user", "content": "Summarise this complaint in two lines: ..."},
    ],
)
print(reply.choices[0].message.content)`],
  js: ["JavaScript", `const res = await fetch("${HOST}/v1/chat/completions", {
  method: "POST",
  headers: {
    "Authorization": \`Bearer \${process.env.${K}}\`,
    "Content-Type": "application/json"
  },
  body: JSON.stringify({
    model: "general",
    messages: [{ role: "user", content: "Summarise this complaint in two lines: ..." }]
  })
});
const data = await res.json();
console.log(data.choices[0].message.content);`],
  java: ["Java", `// Java 11+ HttpClient: fits older billing and ERP applications
var body = """
  {"model": "general",
   "messages": [{"role": "user", "content": "Summarise this complaint in two lines: ..."}]}
  """;
var req = HttpRequest.newBuilder(URI.create("${HOST}/v1/chat/completions"))
    .header("Authorization", "Bearer " + System.getenv("${K}"))
    .header("Content-Type", "application/json")
    .POST(HttpRequest.BodyPublishers.ofString(body))
    .build();
var res = HttpClient.newHttpClient().send(req, HttpResponse.BodyHandlers.ofString());
System.out.println(res.body());`],
};

const ASSISTANT: Record<ApiLang, [string, string]> = {
  curl: ["Shell", `# The assistant brings its own knowledge, tools and guardrails
curl ${HOST}/v1/assistants/bill-explainer/chat \\
  -H "Authorization: Bearer $${K}" \\
  -H "Utinix-On-Behalf-Of: $USER_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '{
    "message": "Why is the October bill so high?",
    "context": {"consumer_no": "1100234567", "bill_month": "2026-10"},
    "language": "bn"
  }'`],
  python: ["Python", `import os, httpx

r = httpx.post(
    "${HOST}/v1/assistants/bill-explainer/chat",
    headers={
        "Authorization": f"Bearer {os.environ['${K}']}",
        "Utinix-On-Behalf-Of": user_token,   # answers respect this officer's access
    },
    json={
        "message": "Why is the October bill so high?",
        "context": {"consumer_no": "1100234567", "bill_month": "2026-10"},
    },
)
data = r.json()
print(data["answer"])
for s in data["sources"]:
    print("-", s["title"], "p.", s["page"])`],
  js: ["JavaScript", `// e.g. behind an "Explain this bill" button in the billing screen
const res = await fetch("${HOST}/v1/assistants/bill-explainer/chat", {
  method: "POST",
  headers: {
    "Authorization": \`Bearer \${process.env.${K}}\`,
    "Utinix-On-Behalf-Of": userToken,
    "Content-Type": "application/json"
  },
  body: JSON.stringify({
    message: "Why is the October bill so high?",
    context: { consumer_no: "1100234567", bill_month: "2026-10" }
  })
});
const { answer, sources } = await res.json();`],
  java: ["Java", `var body = """
  {"message": "Why is the October bill so high?",
   "context": {"consumer_no": "1100234567", "bill_month": "2026-10"}}
  """;
var req = HttpRequest.newBuilder(URI.create("${HOST}/v1/assistants/bill-explainer/chat"))
    .header("Authorization", "Bearer " + System.getenv("${K}"))
    .header("Utinix-On-Behalf-Of", userToken)
    .header("Content-Type", "application/json")
    .POST(HttpRequest.BodyPublishers.ofString(body))
    .build();
var res = HttpClient.newHttpClient().send(req, HttpResponse.BodyHandlers.ofString());`],
};

const EMBED = `<!-- Add to any internal web page: intranet, SAP launchpad, officer portal -->
<script src="${HOST}/embed.js"
  data-assistant="bill-explainer"
  data-sign-in="sso"
  data-position="bottom-right"
  data-language="auto"></script>`;

export function apiSnippet(mode: ApiBoxMode, lang: ApiLang): { lang: string; code: string } {
  if (mode === "embed") return { lang: "HTML", code: EMBED };
  const [l, code] = (mode === "model" ? MODEL : ASSISTANT)[lang];
  return { lang: l, code };
}
