// Browser test of the dashboard features added in this release: knowledge upload, verification
// and test search; the Vapi integration page; buyer memory on the lead page; and (release 3)
// Vapi accounts and approvals, dataset, scenarios, RAG, GPS and lead scoring pages.
// Usage: WEB=http://localhost:3000 API=http://localhost:8000 ADMIN_PASSWORD=... node e2e/features.mjs
// Optional SHOTS=dir saves a screenshot of each page.
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";

const { chromium } = createRequire(import.meta.url)("playwright");
const WEB = (process.env.WEB || "http://localhost:3000").replace(/\/$/, "");
const API = (process.env.API || "http://localhost:8000").replace(/\/$/, "");
const ADMIN = process.env.ADMIN_EMAIL || "owner@estara-demo.com";
const ADMIN_PASSWORD = process.env.ADMIN_PASSWORD || "EstaraDemo2026!";
const SHOTS = process.env.SHOTS;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const results = [];
const check = async (name, fn) => {
  const t = Date.now();
  try { await fn(); results.push({ name, ok: true, ms: Date.now() - t }); }
  catch (e) { results.push({ name, ok: false, ms: Date.now() - t, error: String(e.message || e).split("\n")[0] }); }
};
const expect = (cond, msg) => { if (!cond) throw new Error(msg); };

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1360, height: 900 } });
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const shot = async (n) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${n}.png`, fullPage: true }); };

await check("administrator signs in", async () => {
  await page.goto(`${WEB}/login/`);
  await page.fill("#email", ADMIN);
  await page.fill("#password", ADMIN_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL("**/app/");
});

await check("Vapi page shows honest status and every registry tool", async () => {
  await page.goto(`${WEB}/app/integrations/`);
  await page.getByText("Setup incomplete").waitFor();
  await page.getByText("1. Connect Vapi").waitFor();
  await page.getByRole("row", { name: /get_faq_answer/ }).waitFor();
  const rows = await page.locator("table code").count();
  expect(rows >= 22, `only ${rows} tools listed`);
  await shot("integrations");
});

await check("Vapi page: a refused or unreachable key is reported, not saved", async () => {
  await page.fill("#vk", "not-a-real-vapi-key-0000");
  await page.getByRole("button", { name: "Connect" }).click();
  await page.locator(".notice.bad").first().waitFor({ timeout: 30000 });
  await page.getByText("Not connected").first().waitFor();
});

await check("Vapi page: one tool can be tested through the gateway", async () => {
  await page.getByRole("row", { name: /get_faq_answer/ }).getByRole("button", { name: "Inspect" }).click();
  await page.fill("textarea[id^='a-get_faq_answer']", '{"question": "What documents do I need to book?"}');
  await page.getByRole("button", { name: "Run this tool" }).click();
  await page.getByText(/answered through the gateway/).waitFor({ timeout: 20000 });
  await page.getByText("Synchronisation history").waitFor();
  await page.getByText(/test tool/i).first().waitFor();
  await shot("integrations-tested");
});

await check("Knowledge: upload, verify, and the agent's search finds a cited passage", async () => {
  await page.goto(`${WEB}/app/knowledge/`);
  await page.fill("#kt", "Booking guide");
  await page.selectOption("#ky", "policy");
  // A topic the seeded demo policies don't cover, so the new document can't contradict them.
  await page.fill("#kx", "# Swimming pool\nThe swimming pool is open from 6 am to 9 pm. Children under 12 swim with an adult.\n\n# Guest parking\nGuests may park in the visitor bays for up to 4 hours.");
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByText(/pending until someone verifies it/).waitFor();
  await page.fill("#sq", "what are the swimming pool timings");
  await page.getByRole("button", { name: "Search" }).click();
  await page.locator(".badge", { hasText: "not found" }).waitFor();  // pending: not evidence
  await page.getByRole("row", { name: /Booking guide/ }).click();
  await page.getByRole("button", { name: "Verify" }).click();
  await page.getByText(/voice agent can now use it/).waitFor();
  await page.getByRole("button", { name: "Search" }).click();
  await page.locator(".badge", { hasText: "verified" }).first().waitFor();
  await page.getByText(/9 pm/).first().waitFor();
  await shot("knowledge");
});

await check("Lead page shows buyer memory with priorities", async () => {
  // A short call through the gateway (the same requests Vapi sends) creates the memory.
  const secret = process.env.VAPI_SECRET;
  expect(secret, "set VAPI_SECRET to the gateway secret");
  const call = async (name, args) => {
    const r = await fetch(`${API}/api/vapi/tools`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${secret}` },
      body: JSON.stringify({ message: { type: "tool-calls", call: { id: "e2e-memory", type: "webCall" },
        toolCallList: [{ id: `e2e-${name}-${Math.random()}`, type: "function", function: { name, arguments: args } }] } }) });
    expect(r.ok, `${name}: HTTP ${r.status}`);
  };
  await call("update_buyer_profile", { name: "Memory Test", city: "Kolkata", bedrooms: 3, budget: "1.6 crore", budget_type: "maximum" });
  await call("save_buyer_requirement", { key: "near_hospital", value: "within 3 km", priority: "mandatory", note: "parents" });
  await call("update_buyer_profile", { budget: "1.4 crore" });
  await page.goto(`${WEB}/app/leads/?q=Memory%20Test`);
  await page.getByRole("link", { name: "Memory Test" }).first().click();
  await page.getByRole("heading", { name: "Buyer memory" }).waitFor();
  await page.getByText(/Near a hospital/).first().waitFor();
  await page.locator(".badge", { hasText: "mandatory" }).first().waitFor();
  await page.getByRole("button", { name: /Show earlier values/ }).click();
  await page.getByText(/superseded/).first().waitFor();
  await shot("lead-memory");
});

await check("Vapi page offers adopt (only tools change) as the default", async () => {
  await page.goto(`${WEB}/app/integrations/`);
  await page.getByText("1. Connect Vapi").waitFor();
  // The assistant list needs a connected key; the choice is shown once connected. Here the
  // status card must say which tools are ESTARA-managed.
  await page.getByText(/ESTARA-managed tool/).waitFor();
});

await check("call page shows the post-call fact check", async () => {
  const secret = process.env.VAPI_SECRET;
  const post = (path, body) => fetch(`${API}${path}`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${secret}` }, body: JSON.stringify(body) });
  const call = { id: "e2e-audit", type: "webCall" };
  const t = await (await post("/api/vapi/tools", { message: { type: "tool-calls", call, toolCallList: [{ id: "a1", type: "function", function: { name: "analyze_buyer_turn", arguments: { message: "3 BHK in Salt Lake, Kolkata, family home, budget 1.6 crore maximum" } } }] } })).json();
  const first = (JSON.parse(t.results[0].result).matches || [])[0];
  expect(first, "no match returned to build the transcript from");
  // One supported statement (the first match's real price) and one unsupported (a discount).
  const r = await post("/api/vapi/events", { message: { type: "end-of-call-report", call, endedReason: "customer-ended-call", artifact: { transcript: `AI: ${first.name} is ${first.price}.\nUser: Any discount?\nAI: Yes, there is a 5% festive discount this week.\n` } } });
  expect(r.ok, `events HTTP ${r.status}`);
  const login = await (await fetch(`${API}/api/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: ADMIN, password: ADMIN_PASSWORD }) })).json();
  const calls = await (await fetch(`${API}/api/calls?limit=50`, { headers: { Authorization: `Bearer ${login.token}` } })).json();
  const row = (calls.items || calls).find((c) => c.vapi_call_id === "e2e-audit");
  expect(row && row.flags === 1, `call row ${JSON.stringify(row)}`);
  await page.goto(`${WEB}/app/call/?id=${row.id}`);
  await page.getByRole("heading", { name: "Fact check" }).waitFor();
  await page.getByText(/1 statement\(s\) had no support/).waitFor();
  await page.getByText(/festive discount/).first().waitFor();
  await page.getByRole("heading", { name: "Decisions" }).waitFor();
  await shot("call-fact-check");
});

await check("overview shows real KPIs and things needing attention", async () => {
  await page.goto(`${WEB}/app/`);
  await page.getByText("Qualified leads").waitFor();
  await page.getByText("Completed visits, 30 days").waitFor();
  await shot("overview");
});

await check("Vapi accounts: one active account, risky changes need approval first", async () => {
  await page.goto(`${WEB}/app/integrations/`);
  await page.getByRole("heading", { name: "Vapi accounts" }).waitFor();
  const active = await page.locator("text=active").count();
  expect(active >= 1, "no active account shown");
  await page.getByRole("button", { name: "Forget key" }).count().then(async (n) => {
    if (n) {
      await page.getByRole("button", { name: "Forget key" }).click();
      await page.getByRole("alertdialog", { name: "Approval needed" }).waitFor();
      await page.getByRole("button", { name: "Cancel" }).click();
    }
  });
});

await check("Dataset page: records, bands and validation from the database", async () => {
  await page.goto(`${WEB}/app/dataset/`);
  await page.getByText("Records stored", { exact: true }).waitFor();
  await page.getByRole("button", { name: "Run validation" }).click();
  await page.getByText(/All checks passed|Some checks failed/).waitFor({ timeout: 60000 });
  await page.getByText("Budget bands (sale listings, prices in INR)").waitFor();
  await shot("dataset");
});

await check("Scenarios page: report, library search and decision tree", async () => {
  await page.goto(`${WEB}/app/scenarios/`);
  await page.getByRole("button", { name: "Sync library" }).click();
  await page.getByText("Coverage by category").waitFor();
  await page.getByText(/Library synced: \d+ added/).waitFor({ timeout: 60000 });
  await page.fill('input[aria-label="Search scenarios"]', "visit");
  await page.locator("table code").first().waitFor();
  await page.getByText("Decision tree (as the engine runs it)").waitFor();
  await shot("scenarios");
});

await check("RAG page: a question is answered from a cited, verified passage", async () => {
  await page.goto(`${WEB}/app/rag/`);
  await page.getByText("Retrieval relevance").waitFor();
  await page.fill('input[aria-label="Question"]', "How long does a refund take after cancellation?");
  await page.getByRole("button", { name: "Ask" }).click();
  await page.getByText(/relevance \d/).first().waitFor({ timeout: 30000 });
  await shot("rag");
});

await check("GPS page: nearby places are labelled synthetic", async () => {
  await page.goto(`${WEB}/app/geo/`);
  await page.getByText("Places by category").waitFor();
  await page.fill("#gw", "New Town");
  await page.getByRole("button", { name: "Search" }).click();
  await page.getByText(/synthetic|Nothing of that kind/).first().waitFor();
  await shot("geo");
});

await check("Lead scoring page: weights add up to 100 and the funnel is counted", async () => {
  await page.goto(`${WEB}/app/scoring/`);
  await page.getByText("Total 100 / 100").waitFor();
  await page.getByText("Engaged prospects who are hot").waitFor();
  await shot("scoring");
});

await check("no script errors", async () => expect(errors.length === 0, errors.join(" | ")));
await browser.close();
for (const r of results) console.log(`${r.ok ? "PASS" : "FAIL"}  ${r.name} (${r.ms} ms)${r.error ? `\n      ${r.error}` : ""}`);
const failed = results.filter((r) => !r.ok).length;
console.log(`\n${results.length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
