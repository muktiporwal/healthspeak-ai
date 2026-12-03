// End to end (synthetic data only): staff can SEE urgent and untranslated intakes and why.
//
// Needs the API in development mode. Run the API with AI_ENABLED=false so that the Hindi intake stays
// untranslated (that is the case being checked).
import { launch } from "./cdp.mjs";

const [, , BROWSER, SEED_PW] = process.argv;
const APP = process.env.E2E_APP || "http://127.0.0.1:5173/";
const API = process.env.E2E_API || "http://127.0.0.1:8000/api";
const results = [];
const check = (name, ok, extra = "") => { results.push({ name, ok }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${extra ? "  — " + String(extra).slice(0, 200) : ""}`); };
const page = await launch({ browser: BROWSER });
const t = (js) => page.eval(`window.__t.${js}`);

const stamp = Date.now().toString().slice(-7);
const SELF = `SAFE${stamp} I have been thinking about suicide.`;
const HINDI = `SAFE${stamp} मुझे कुछ अजीब लग रहा है`;
const PAST = `SAFE${stamp} I tried to kill myself five years ago.`;

const api = (path, options = {}) => page.eval(`fetch('${API}${path}', ${JSON.stringify(options)}).then(async r => ({status: r.status, body: await r.json()}))`);
const json = (token, body) => ({ method: "POST", headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: JSON.stringify(body || {}) });

async function submitAs(n, content, language) {
  const consent = (await api("/consent/current?language=en")).body;
  const reg = await api("/patients/register", json(null, { full_name: `E2E Safety ${stamp} ${n}`, phone: `9${n}${stamp}0`, date_of_birth: "1991-05-05",
    gender: "male", password: `E2E-Safety-${stamp}`, consent: { version: consent.version, granted: true, language: "en" } }));
  const token = reg.body.access_token;
  const conv = (await api("/conversations", json(token))).body;
  const reply = (await api(`/conversations/${conv.id}/messages`, json(token, { content, language }))).body.assistant_message;
  const sent = await api(`/conversations/${conv.id}/submit`, json(token));
  return { reply, status: sent.status };
}

const row = (marker) => page.eval(`(() => { const rows = [...document.querySelectorAll('.queue-row:not(.queue-head)')];
  const i = rows.findIndex(r => r.innerText.includes(${JSON.stringify(marker)}));
  const r = rows[i]; const q = (s) => r && r.querySelector(s)?.innerText;
  return { index: i, priority: q('[data-testid=priority-chip]'), safety: q('[data-testid=safety-chip]'), analysis: q('[data-testid=analysis-chip]'),
           firstNormal: rows.findIndex(x => x.querySelector('[data-testid=priority-chip]')?.innerText === 'Normal') }; })()`);
const open = async (marker) => {
  await page.eval(`[...document.querySelectorAll('.queue-row')].find(r => r.innerText.includes(${JSON.stringify(marker)})).querySelector('button').click()`);
  await page.waitFor("window.__t.has('Review intake') && document.querySelector('[data-testid=priority-panel]')", 20000);
  return page.eval("document.querySelector('[data-testid=safety-panel]')?.innerText || ''");
};
const back = async () => {
  await t("btn('Back to overview')");
  await page.waitFor("window.__t.has('Intakes awaiting review')", 20000);
  await page.waitFor(`window.__t.has('SAFE${stamp}')`, 20000);
};

try {
  await page.goto(APP);
  await page.waitFor("window.__t.has('Your Language')");

  const self = await submitAs(1, SELF, "en");
  check("a current self-harm statement gets the emergency number and is marked urgent in the chat",
        self.reply.meta.urgent === true && /112/.test(self.reply.content) && self.status === 201);
  const hindi = await submitAs(2, HINDI, "hi");
  check("an untranslated Hindi message still gets the emergency number", /112/.test(hindi.reply.content) && hindi.status === 201);
  const past = await submitAs(3, PAST, "en");
  check("a past attempt is not marked urgent but still gets the number", past.reply.meta.urgent === false && /112/.test(past.reply.content));

  await t("btn('Log in')");
  await page.waitFor("window.__t.has('Welcome Back')");
  await t(`set(window.__t.byPh('Enter your email or mobile'), 'staff@example.com')`);
  await t(`set(window.__t.byPh('Enter your password'), ${JSON.stringify(SEED_PW)})`);
  await t("btn('Log in')");
  await page.waitFor("window.__t.has('Intakes awaiting review')");
  await page.waitFor(`window.__t.has('SAFE${stamp}')`, 30000);

  const s = await row("thinking about suicide");
  check("the queue shows the self-harm intake as Urgent with a safety note", s.priority === "Urgent" && s.safety === "Safety note", JSON.stringify(s));
  check("it is listed before normal intakes", s.firstNormal === -1 || s.index < s.firstNormal, JSON.stringify(s));
  const h = await row("अजीब");
  check("the untranslated intake is listed and marked Not analysed", h.index >= 0 && h.analysis === "Not analysed" && h.safety === "Safety note", JSON.stringify(h));
  const p = await row("five years ago");
  check("the past attempt is listed as Normal with a safety note", p.priority === "Normal" && p.safety === "Safety note", JSON.stringify(p));

  let panel = await open("thinking about suicide");
  check("the review screen says why it is urgent", /Why urgent:/.test(panel) && /self-harm/i.test(panel) && /Provisional/i.test(panel), panel);
  check("it shows the analysis status and the patient's own words", /analysis completed/i.test(panel) && panel.includes("I have been thinking about suicide."), panel);
  const priority = await page.eval("document.querySelector('[data-testid=priority-panel]').innerText");
  check("the priority panel shows the saved reason", /Urgent/.test(priority) && /self-harm/i.test(priority), priority);
  await back();

  panel = await open("अजीब");
  check("the untranslated intake says it was not analysed and shows the original words",
        /NOT analysed/.test(panel) && panel.includes("अजीब") && /could not be translated/i.test(panel), panel);
  await back();

  panel = await open("five years ago");
  check("the past attempt shows a note without claiming urgency", /described as past/i.test(panel) && !/Why urgent:/.test(panel), panel);
} catch (e) {
  check("script error", false, e.message);
  console.log("PAGE TEXT:", (await page.text().catch(() => "")).slice(0, 700));
  console.log("TOAST:", await t("toast()").catch(() => ""));
} finally {
  const failed = results.filter((r) => !r.ok).length;
  console.log(`${results.length - failed}/${results.length} checks passed`);
  const errs = page.consoleErrors.filter((x) => !/Failed to load resource|favicon/i.test(x));
  if (errs.length) console.log("console errors:", errs.slice(0, 3).join(" | "));
  await page.close();
  process.exit(failed ? 1 : 0);
}
