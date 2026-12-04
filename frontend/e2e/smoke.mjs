#!/usr/bin/env node
// Browser smoke test for the Control Centre.
//
// Starts a real jarvisd on a throwaway data directory (voice engines off, no internet services),
// then drives Chromium through first-run setup, every page, the terminal, a plugin that needs a
// PIN to enable, and a question answered by that plugin. It fails on any page error, console
// error or server error. Screenshots go to e2e/screenshots/ (git-ignored).
//
//   node e2e/smoke.mjs            # uses ../.venv/bin/python
//   JARVIS_PYTHON=python3 node e2e/smoke.mjs
//
// Nothing here talks to an Echo Dot or to Anthropic.

import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "..", "..");
const python = process.env.JARVIS_PYTHON || join(repo, ".venv", "bin", "python");
const shots = join(here, "screenshots");
mkdirSync(shots, { recursive: true });

const PASSWORD = "Smoke-Test-Pass-42";
const PIN = "2468";
const PAGES = [
  ["overview", "Overview"],
  ["devices", "Devices"],
  ["ai", "AI models"],
  ["voice", "Voice"],
  ["integrations", "Integrations"],
  ["automations", "Automations"],
  ["plugins", "Plugins"],
  ["terminal", "Terminal"],
  ["logs", "Logs"],
  ["updates", "Updates & backups"],
  ["settings", "Settings"],
];

const freePort = () =>
  new Promise((ok, fail) => {
    const s = createServer();
    s.unref();
    s.on("error", fail);
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => ok(port));
    });
  });

async function waitForHealth(base, child, ms = 30000) {
  const until = Date.now() + ms;
  while (Date.now() < until) {
    if (child.exitCode !== null) throw new Error(`jarvisd exited with ${child.exitCode}`);
    try {
      const r = await fetch(`${base}/api/v1/health`);
      if (r.ok) return;
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("jarvisd did not become healthy");
}

const failures = [];
let currentPage = null;
const step = async (name, fn) => {
  const t = Date.now();
  try {
    await fn();
    console.log(`  ok   ${name} (${Date.now() - t} ms)`);
  } catch (e) {
    failures.push(`${name}: ${e.message.split("\n")[0]}`);
    console.log(`  FAIL ${name}: ${e.message.split("\n")[0]}`);
    await currentPage?.screenshot({ path: join(shots, `FAIL-${name.replace(/\W+/g, "-")}.png`) }).catch(() => {});
  }
};

const data = mkdtempSync(join(tmpdir(), "jarvis-smoke-"));
const port = await freePort();
const base = `http://127.0.0.1:${port}`;
const env = {
  ...process.env,
  JARVIS__VOICE__ASR__ENGINE: "disabled",
  JARVIS__VOICE__WAKE__ENGINE: "disabled",
  JARVIS__VOICE__TTS__ENGINE: "tone",
  JARVIS__SERVER__MDNS: "false",
  JARVIS__UPDATES__AUTO_CHECK: "false",
};
delete env.ANTHROPIC_API_KEY;
const serverLog = [];
const child = spawn(python, ["-m", "jarvis.main", "--data-dir", data, "--host", "127.0.0.1", "--port", String(port), "--log-level", "WARNING"], {
  cwd: repo,
  env,
  stdio: ["ignore", "pipe", "pipe"],
});
child.stdout.on("data", (b) => serverLog.push(String(b)));
child.stderr.on("data", (b) => serverLog.push(String(b)));
// Never leave a jarvisd behind, even if this script is interrupted.
const killChild = () => child.exitCode === null && child.kill("SIGKILL");
process.on("exit", killChild);
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => process.exit(130));

let browser;
try {
  console.log(`jarvisd on ${base}, data in ${data}`);
  await waitForHealth(base, child);
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  currentPage = page;
  const problems = [];
  page.on("pageerror", (e) => problems.push(`page error: ${e.message}`));
  page.on("console", (m) => {
    // failed requests are reported with their URL by the response handler below
    if (m.type() === "error" && !/Failed to load resource/.test(m.text())) problems.push(`console: ${m.text()}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 500 || r.status() === 404) problems.push(`HTTP ${r.status()} ${r.request().method()} ${r.url()}`);
    if (r.status() === 401 || r.status() === 429) console.log(`       (${r.status()} ${r.request().method()} ${r.url()})`);
  });
  const checkProblems = (where) => {
    if (problems.length) {
      const list = problems.splice(0);
      throw new Error(`${where}: ${list.join(" | ")}`);
    }
  };

  await step("first-run setup creates the owner", async () => {
    await page.goto(base + "/");
    await page.getByRole("heading", { name: /owner account/i }).waitFor({ timeout: 10000 });
    const inputs = page.locator("form input");
    // The setup code is pre-filled because this browser is on the same machine.
    if (!(await inputs.nth(0).inputValue())) throw new Error("setup code was not pre-filled for a loopback client");
    await inputs.nth(1).fill("owner");
    await inputs.nth(2).fill(PASSWORD);
    await inputs.nth(3).fill(PASSWORD);
    await inputs.nth(4).fill(PIN);
    await page.locator("form button[type=submit]").click();
    await page.locator(".topbar").waitFor({ timeout: 10000 });
    await page.screenshot({ path: join(shots, "00-after-setup.png") });
    checkProblems("setup");
  });

  for (const [i, [id, title]] of PAGES.entries()) {
    await step(`page ${id} renders`, async () => {
      await page.goto(`${base}/#/${id}`);
      await page.getByRole("heading", { level: 1, name: title, exact: true }).waitFor({ timeout: 10000 });
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(300);
      await page.screenshot({ path: join(shots, `${String(i + 1).padStart(2, "0")}-${id}.png`), fullPage: true });
      checkProblems(id);
    });
  }

  await step("terminal runs a command and refuses a shell", async () => {
    await page.goto(`${base}/#/terminal`);
    const input = page.getByLabel("Command");
    await input.fill("status");
    await input.press("Enter");
    await page.locator(".term-out").getByText(/JARVIS OS v\d/).first().waitFor({ timeout: 5000 });
    await input.fill("rm -rf /");
    await input.press("Enter");
    await page.locator(".term-line.err").last().waitFor({ timeout: 5000 });
    const err = await page.locator(".term-line.err").last().innerText();
    if (!/unknown command/i.test(err)) throw new Error(`expected an unknown-command error, got: ${err}`);
    checkProblems("terminal");
  });

  await step("a wrong PIN is refused and the right one enables a plugin", async () => {
    await page.goto(`${base}/#/plugins`);
    const card = page.locator(".card", { hasText: "Unit converter" });
    await card.getByRole("button", { name: /enable/i }).click();
    const dialog = page.locator(".modal");
    await dialog.locator("input[type=password]").fill("0000");
    await dialog.getByRole("button", { name: "Enable" }).click();
    await page.locator(".toast", { hasText: /password or PIN/i }).waitFor({ timeout: 5000 });
    await dialog.locator("input[type=password]").fill(PIN);
    await dialog.getByRole("button", { name: "Enable" }).click();
    await card.getByText("running").waitFor({ timeout: 10000 });
    await page.screenshot({ path: join(shots, "20-plugin-enabled.png") });
    problems.splice(0); // the refused PIN logs a 401 by design
  });

  await step("the plugin answers a question locally", async () => {
    await page.goto(`${base}/#/overview`);
    const ask = page.getByLabel("Ask Jarvis");
    await ask.fill("convert 5 miles to kilometres");
    await ask.press("Enter");
    await page.locator(".bubble.jarvis", { hasText: "8.05 kilometres" }).waitFor({ timeout: 10000 });
    await page.locator(".bubble.jarvis .meta", { hasText: "answered locally" }).waitFor();
    await page.screenshot({ path: join(shots, "21-ask.png") });
    checkProblems("ask");
  });

  await step("the local model card explains itself and saves a setting", async () => {
    await page.goto(`${base}/#/ai`);
    const card = page.locator(".card", { hasText: "Local model" }).first();
    await card.getByText("Not installed").waitFor({ timeout: 10000 });
    await card.getByText(/deploy\/install\.sh --local-ai|hasn't been downloaded/).first().waitFor();
    await card.getByText("Check Wikipedia first when online", { exact: false }).click();
    await page.locator(".toast", { hasText: "Saved" }).waitFor({ timeout: 5000 });
    const cfg = await page.evaluate(async () => (await fetch("/api/v1/config")).json());
    if (cfg.ai.local.check_wikipedia !== false) throw new Error("the Wikipedia setting wasn't saved");
    await page.screenshot({ path: join(shots, "22-local-model.png") });
    checkProblems("local model");
  });

  await step("sensitive settings ask for the PIN", async () => {
    await page.goto(`${base}/#/settings`);
    await page.getByRole("tab", { name: "Security" }).click();
    await page.getByText("Let anyone near a speaker hear calendar and email summaries").click();
    const dialog = page.locator(".modal", { hasText: "Confirm security change" });
    await dialog.waitFor({ timeout: 5000 });
    await dialog.getByRole("button", { name: "Cancel" }).click();
    const cfg = await page.evaluate(async () => (await fetch("/api/v1/config")).json());
    if (cfg.security.voice_personal_data !== false) throw new Error("setting changed without a PIN");
    checkProblems("settings");
  });

  await step("a member's calendar and email access and the data export need the PIN", async () => {
    const made = await page.evaluate(async (pin) => {
      const r = await fetch("/api/v1/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: "teen", password: "Teen-Password-9", role: "member", confirm_pin: pin }),
      });
      return r.status;
    }, PIN);
    if (made !== 200) throw new Error(`could not add a member: HTTP ${made}`);
    await page.goto(`${base}/#/settings`);
    await page.getByRole("tab", { name: "Household" }).click();
    await page.getByLabel("Let teen read the linked calendar and email").click();
    const grant = page.locator(".modal", { hasText: "Confirm security change" });
    await grant.getByText("Let teen read the linked calendar and email, in the Control Centre").waitFor({ timeout: 5000 });
    await grant.locator("input[type=password]").fill(PIN);
    await grant.getByRole("button", { name: "Save" }).click();
    await grant.waitFor({ state: "detached", timeout: 5000 });
    const cfg = await page.evaluate(async () => (await fetch("/api/v1/config")).json());
    if (!cfg.security.personal_data_users.includes("teen")) throw new Error("the grant was not saved");
    if (!(await page.getByLabel("Let teen read the linked calendar and email").isChecked())) throw new Error("switch not shown on");
    await page.screenshot({ path: join(shots, "22-household.png") });

    await page.getByRole("tab", { name: "Privacy & data" }).click();
    await page.getByRole("button", { name: "Download export…" }).click();
    const exp = page.locator(".modal", { hasText: "Export household data" });
    await exp.locator("input[type=password]").fill("0000");
    await exp.getByRole("button", { name: "Download" }).click();
    await page.waitForTimeout(500);
    if (!(await exp.isVisible())) throw new Error("a wrong PIN closed the export dialog");
    await exp.locator("input[type=password]").fill(PIN);
    const [download] = await Promise.all([page.waitForEvent("download"), exp.getByRole("button", { name: "Download" }).click()]);
    const { readFile } = await import("node:fs/promises");
    const exported = JSON.parse(await readFile(await download.path(), "utf8"));
    for (const key of ["memories", "schedules", "training_examples", "secret_names"])
      if (!(key in exported)) throw new Error(`export has no ${key}`);
    checkProblems("privacy");
  });

  await step("a device gets its own room and wake sensitivity", async () => {
    const attached = await page.evaluate(async () => (await fetch("/api/v1/devices/simulator/attach", { method: "POST" })).status);
    if (attached !== 200) throw new Error(`could not attach the simulator: HTTP ${attached}`);
    await page.goto(`${base}/#/devices`);
    await page.getByRole("button", { name: "Edit" }).first().click();
    const dialog = page.locator(".modal", { hasText: "Edit Simulator" });
    await dialog.getByLabel("Room").fill("Kitchen");
    await dialog.getByText("Its own wake word sensitivity").click();
    await dialog.getByLabel("Wake threshold for this device").fill("0.7");
    await dialog.getByRole("button", { name: "Save" }).click();
    await dialog.waitFor({ state: "detached", timeout: 5000 });
    const sim = (await page.evaluate(async () => (await fetch("/api/v1/devices")).json())).find((d) => d.id === "simulator");
    if (sim.room !== "Kitchen" || sim.settings?.wake_threshold !== 0.7)
      throw new Error(`device settings not saved: ${JSON.stringify({ room: sim.room, settings: sim.settings })}`);
    checkProblems("devices");
  });

  await step("email contacts can be added and removed", async () => {
    await page.goto(`${base}/#/integrations`);
    await page.getByLabel("Contact name").fill("Mum");
    await page.getByLabel("Contact email address").fill("mum@example.com");
    await page.getByRole("button", { name: "Add contact" }).click();
    await page.getByText("mum@example.com").waitFor({ timeout: 5000 });
    let saved = await page.evaluate(async () => (await fetch("/api/v1/integrations/email/contacts")).json());
    if (saved.contacts.mum !== "mum@example.com") throw new Error(`contact not saved: ${JSON.stringify(saved)}`);
    await page.locator(".list .row", { hasText: "mum@example.com" }).getByRole("button", { name: "Remove" }).click();
    await page.getByText("No contacts yet.").waitFor({ timeout: 5000 });
    checkProblems("email contacts");
  });

  await step("signing out returns to the login page", async () => {
    await page.getByRole("button", { name: /sign out/i }).click();
    await page.getByRole("heading", { name: /sign in/i }).waitFor({ timeout: 5000 });
  });
} catch (e) {
  failures.push(`fatal: ${e.message}`);
} finally {
  await browser?.close();
  if (child.exitCode === null) {
    child.kill("SIGTERM"); // also checks that jarvisd shuts down cleanly
    const stopped = await Promise.race([
      new Promise((r) => child.once("exit", () => r(true))),
      new Promise((r) => setTimeout(() => r(false), 10000)),
    ]);
    if (!stopped) {
      failures.push("jarvisd did not stop within 10 s of SIGTERM");
      child.kill("SIGKILL");
    }
  }
  rmSync(data, { recursive: true, force: true });
}

if (failures.length) {
  console.log(`\n${failures.length} failure(s):\n - ${failures.join("\n - ")}`);
  const tail = serverLog.join("").split("\n").slice(-30).join("\n");
  if (tail.trim()) console.log(`\njarvisd output (last lines):\n${tail}`);
  process.exit(1);
}
console.log(`\nAll checks passed. Screenshots in ${shots}`);
