// End to end (synthetic data only): staff see the experimental model advice, kept apart from the saved priority.
//
// Needs trained models (`python -m app.ml.train`), the API in development mode and AI_ENABLED=false.
import { launch } from "./cdp.mjs";

const [, , BROWSER, SEED_PW] = process.argv;
const APP = process.env.E2E_APP || "http://127.0.0.1:5173/";
const API = process.env.E2E_API || "http://127.0.0.1:8000/api";
const results = [];
const check = (name, ok, extra = "") => { results.push({ name, ok }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${extra ? "  — " + String(extra).slice(0, 300) : ""}`); };
const page = await launch({ browser: BROWSER });
const t = (js) => page.eval(`window.__t.${js}`);

const stamp = Date.now().toString().slice(-7);
const GAP = `ML${stamp} My eyes sting and everything looks hazy.`;
const EMERGENCY = `ML${stamp} I have crushing chest pain right now.`;

const api = (path, options = {}) => page.eval(`fetch('${API}${path}', ${JSON.stringify(options)}).then(async r => ({status: r.status, body: await r.json()}))`);
const json = (token, body) => ({ method: "POST", headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: JSON.stringify(body || {}) });

async function submitAs(n, content) {
  const consent = (await api("/consent/current?language=en")).body;
  const reg = await api("/patients/register", json(null, { full_name: `E2E Model ${stamp} ${n}`, phone: `8${n}${stamp}0`, date_of_birth: "1991-05-05",
    gender: "male", password: `E2E-Model-${stamp}`, consent: { version: consent.version, granted: true, language: "en" } }));
  const token = reg.body.access_token;
  const conv = (await api("/conversations", json(token))).body;
  await api(`/conversations/${conv.id}/messages`, json(token, { content, language: "en" }));
  return (await api(`/conversations/${conv.id}/submit`, json(token))).status;
}

const open = async (marker) => {
  await page.eval(`[...document.querySelectorAll('.queue-row')].find(r => r.innerText.includes(${JSON.stringify(marker)})).querySelector('button').click()`);
  await page.waitFor("document.querySelector('[data-testid=ml-advice]') && document.querySelector('[data-testid=priority-panel]')", 20000);
  const text = (id) => page.eval(`document.querySelector('[data-testid=${id}]').innerText`);
  return { advice: await text("ml-advice"), department: await text("ml-department"), priority: await text("ml-priority"),
           saved: await text("priority-panel"), all: await page.text() };
};
const back = async () => {
  await t("btn('Back to overview')");
  await page.waitFor("window.__t.has('Intakes awaiting review')", 20000);
  await page.waitFor(`window.__t.has('ML${stamp}')`, 20000);
};

try {
  await page.goto(APP);
  await page.waitFor("window.__t.has('Your Language')");
  check("both synthetic intakes are submitted", (await submitAs(1, GAP)) === 201 && (await submitAs(2, EMERGENCY)) === 201);

  await t("btn('Log in')");
  await page.waitFor("window.__t.has('Welcome Back')");
  await t(`set(window.__t.byPh('Enter your email or mobile'), 'staff@example.com')`);
  await t(`set(window.__t.byPh('Enter your password'), ${JSON.stringify(SEED_PW)})`);
  await t("btn('Log in')");
  await page.waitFor("window.__t.has('Intakes awaiting review')");
  await page.waitFor(`window.__t.has('ML${stamp}')`, 30000);

  let v = await open("everything looks hazy");
  check("staff see that the model is experimental and synthetic", /synthetic training data, not clinically validated/i.test(v.advice), v.advice);
  check("the department advice shows a confidence and top choices", /\d+%/.test(v.department) && /top choices/i.test(v.department), v.department);
  check("a gap in the rules is filled and labelled as the model's", /Ophthalmology/.test(v.department) && /Experimental model suggests Ophthalmology/.test(v.all), v.department);
  check("the priority model is labelled experimental, shadow only and unused", /shadow only - not used/i.test(v.priority) && /saved priority/i.test(v.priority), v.priority);
  check("staff are told what the models may not do", /does not\s+determine the actual priority/i.test(v.advice) && /Emergency rules override/i.test(v.advice) && /clinician-labelled/i.test(v.advice), v.advice);
  check("the saved priority stays Normal", /Normal/.test(v.saved), v.saved);
  await back();

  v = await open("crushing chest pain");
  check("an emergency rule is said to decide, not the model", /The rule decides/.test(v.priority), v.priority);
  check("the saved priority is Urgent", /Urgent/.test(v.saved), v.saved);
} catch (e) {
  check("script error", false, e.message);
  console.log("PAGE TEXT:", (await page.text().catch(() => "")).slice(0, 900));
} finally {
  const failed = results.filter((r) => !r.ok).length;
  console.log(`${results.length - failed}/${results.length} checks passed`);
  const errs = page.consoleErrors.filter((x) => !/Failed to load resource|favicon/i.test(x));
  if (errs.length) console.log("console errors:", errs.slice(0, 3).join(" | "));
  await page.close();
  process.exit(failed ? 1 : 0);
}
