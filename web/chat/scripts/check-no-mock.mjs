// Fails the build when mock code ships in a bundle that was not built with VITE_FEATURE_MOCK=1
// (issue #156, #64 review). Run after `vite build`; reads dist/.
import { existsSync, readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const dist = fileURLToPath(new URL("../dist", import.meta.url));
const mock = process.env.VITE_FEATURE_MOCK === "1";

// Vite copies public/ as is; the worker is only wanted in a mock build.
if (!mock) rmSync(join(dist, "mockServiceWorker.js"), { force: true });

const walk = (dir) =>
  readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });

if (mock) {
  console.log("check-no-mock: mock build requested (VITE_FEATURE_MOCK=1), skipping");
  process.exit(0);
}

const bad = [];
if (existsSync(join(dist, "mockServiceWorker.js"))) bad.push("mockServiceWorker.js");
for (const f of walk(dist)) {
  if (!/\.(js|mjs|html|json)$/.test(f)) continue;
  const text = readFileSync(f, "utf-8");
  for (const needle of ["setupWorker", "mockServiceWorker", "msw/browser", "[MSW]"]) {
    if (text.includes(needle)) bad.push(`${f.slice(dist.length + 1)} contains "${needle}"`);
  }
}
if (bad.length > 0) {
  console.error("check-no-mock: mock code found in a non-mock build:\n  " + bad.join("\n  "));
  process.exit(1);
}
console.log("check-no-mock: dist has no mock code");
