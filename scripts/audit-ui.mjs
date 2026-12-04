// Local generated-demo audits only. Never pass a production session to Lighthouse.
import lighthouse from "lighthouse";
import { launch } from "chrome-launcher";
import { ReportGenerator } from "lighthouse/report/generator/report-generator.js";
import { writeFile, mkdir } from "node:fs/promises";
import path from "node:path";
const [mode = "login", prefix = "var/audits/login"] = process.argv.slice(2);
const origin = "http://127.0.0.1:8091";
let cookie;
if (mode === "viewer") {
  const r = await fetch(origin + "/api/auth/login", {
    method: "POST",
    headers: { Origin: origin, "Content-Type": "application/json" },
    body: JSON.stringify({ username: "demo", password: "demo-camera-viewer" }),
  });
  if (!r.ok) throw new Error("Start the local generated demo before auditing");
  cookie = r.headers.get("set-cookie").split(";")[0];
}
const chrome = await launch({ chromeFlags: ["--headless=new"] });
try {
  const result = await lighthouse(origin + "/", {
    port: chrome.port,
    onlyCategories: ["performance", "accessibility", "best-practices"],
    logLevel: "error",
    ...(cookie ? { extraHeaders: { Cookie: cookie } } : {}),
  });
  // Reports may include request headers. Remove the disposable session everywhere.
  const safe = JSON.parse(
    JSON.stringify(result.lhr).replaceAll(
      cookie || "__NO_SESSION__",
      "[redacted]",
    ),
  );
  delete safe.configSettings.extraHeaders;
  await mkdir(path.dirname(prefix), { recursive: true });
  await writeFile(prefix + ".json", JSON.stringify(safe, null, 2));
  await writeFile(
    prefix + ".html",
    ReportGenerator.generateReport(safe, "html"),
  );
  console.log(
    JSON.stringify({
      mode,
      scores: Object.fromEntries(
        Object.entries(safe.categories).map(([k, v]) => [k, v.score]),
      ),
      metrics: Object.fromEntries(
        [
          "first-contentful-paint",
          "largest-contentful-paint",
          "total-blocking-time",
          "cumulative-layout-shift",
          "total-byte-weight",
        ].map((k) => [k, safe.audits[k]?.displayValue]),
      ),
    }),
  );
} finally {
  await chrome.kill();
  if (cookie)
    await fetch(origin + "/api/auth/logout", {
      method: "POST",
      headers: { Origin: origin, Cookie: cookie },
    });
}
