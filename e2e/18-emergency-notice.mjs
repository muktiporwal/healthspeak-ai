// End to end (synthetic data only): the emergency number is always on the patient intake screens - before,
// during and after typing, on desktop and mobile, and when the backend cannot be reached at all.
import { writeFileSync } from "node:fs";
import { launch, sleep } from "./cdp.mjs";

const [, , BROWSER] = process.argv;
const APP = process.env.E2E_APP || "http://127.0.0.1:5173/";
const API = process.env.E2E_API || "http://127.0.0.1:8000/api";
const results = [];
const check = (name, ok, extra = "") => { results.push({ name, ok }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${extra ? "  — " + String(extra).slice(0, 220) : ""}`); };
const page = await launch({ browser: BROWSER });
const t = (js) => page.eval(`window.__t.${js}`);
const stamp = Date.now().toString().slice(-7);

// Visible = rendered, inside the viewport and not covered by anything, in the given container.
const notice = (scope = "body") => page.eval(`(() => {
  const el = document.querySelector('${scope} [data-testid=emergency-notice]');
  if (!el) return { visible: false };
  const link = el.querySelector('a');
  const r = link.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return { visible: r.width > 0 && r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth && link.contains(hit),
           href: link.getAttribute('href'), text: el.innerText, overflow: document.documentElement.scrollWidth > innerWidth + 1,
           top: Math.round(r.top), height: Math.round(el.getBoundingClientRect().height) };
})()`);
const good = (n) => n.visible && n.href === "tel:112" && /call 112/i.test(n.text) && /Do not wait for HealthSpeak AI/.test(n.text);
// A visitor who is not logged in: landing -> voice screen -> text chat. None of it needs the backend.
const openVoice = async () => {
  await page.goto(APP);
  await page.waitFor("window.__t.has('Voice Input')", 20000);
  await t("btn('Voice Input')");
  await page.waitFor("document.querySelector('.voice-screen')", 20000);
};
const openChat = async () => {
  await openVoice();
  await t("btn('Skip to text chat')");
  await page.waitFor("document.querySelector('.chat-page')", 20000);
};
// Optional screenshots for a human look: set E2E_SHOTS to a folder.
const shot = async (name) => {
  if (!process.env.E2E_SHOTS) return;
  const { data } = await page.send("Page.captureScreenshot", { format: "png" });
  writeFileSync(`${process.env.E2E_SHOTS}/${name}.png`, Buffer.from(data, "base64"));
};
const viewport = (width, height, mobile) => page.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
const block = async (on) => {
  await page.send("Network.enable");
  await page.send("Network.setBlockedURLs", { urls: on ? [`${API}/*`] : [] });
};
const apiReachable = () => page.eval(`fetch('${API}/health/live').then(() => true).catch(() => false)`);
const send = async (text) => {
  await page.eval(`window.__t.set(document.querySelector('.sendline input'), ${JSON.stringify(text)})`);
  await page.eval(`document.querySelector('.sendline button').click()`);
};

try {
  // ---------- backend unreachable from the first request ----------
  await page.goto(APP);
  await block(true);
  await page.waitFor("window.__t.has('Voice Input')", 20000);
  check("the backend really is unreachable for this part", !(await apiReachable()));
  for (const [label, w, h, mobile] of [["desktop", 1280, 800, false], ["mobile", 360, 640, true]]) {
    await viewport(w, h, mobile);
    await openChat();
    let n = await notice(".chat-page");
    check(`[${label}, backend down] shown before typing`, good(n) && !n.overflow, JSON.stringify(n));
    await shot(`${label}-chat`);
    await page.eval(`window.__t.set(document.querySelector('.sendline input'), 'my father is not breathing')`);
    n = await notice(".chat-page");
    check(`[${label}, backend down] shown while typing`, good(n), JSON.stringify(n));
    await page.eval("window.scrollTo(0, document.documentElement.scrollHeight)");
    await sleep(200);
    n = await notice(".chat-page");
    check(`[${label}, backend down] stays on screen after scrolling to the composer`, good(n), JSON.stringify(n));
    await page.eval(`document.querySelector('.sendline button').click()`);
    await sleep(800);
    // a visitor must log in before sending: the number has to follow them to that screen
    await page.waitFor("document.querySelector('.auth-main')", 20000);
    n = await notice(".auth-main");
    check(`[${label}, backend down] shown after trying to send (log-in screen)`, good(n) && !n.overflow, JSON.stringify(n));
    await shot(`${label}-login`);
  }

  // ---------- backend up for sign-up and a message, then it goes away ----------
  await block(false);
  await viewport(360, 640, true);
  await page.goto(APP);
  const token = await page.eval(`(async () => {
    const consent = await (await fetch('${API}/consent/current?language=en')).json();
    const r = await fetch('${API}/patients/register', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
      full_name: 'E2E Notice ${stamp}', phone: '95${stamp}1', date_of_birth: '1990-01-01', gender: 'female',
      password: 'E2E-Notice-${stamp}', consent: { version: consent.version, granted: true, language: 'en' } }) });
    return (await r.json()).access_token; })()`);
  await page.eval(`sessionStorage.setItem('healthspeak.token', ${JSON.stringify(token)})`);
  await page.goto(APP);
  await page.waitFor("document.querySelector('.patient-layout') && window.__t.has('Start Text Chat')", 20000);
  await t("btn('Start Text Chat')");
  await page.waitFor("document.querySelector('.chat-page')", 20000);
  await send(`NOTICE${stamp} I have a mild cough since yesterday.`);
  await page.waitFor("document.querySelectorAll('.message').length >= 3", 20000);
  await page.eval("window.scrollTo(0, document.documentElement.scrollHeight)");
  await sleep(300);
  let n = await notice(".chat-page");
  check("[mobile] still on screen after a message and a reply (no emergency detected)", good(n), JSON.stringify(n));
  check("[mobile] the notice leaves most of the screen to the chat", n.height <= 640 * 0.28, String(n.height));
  await block(true);
  await send("another line while the backend is down");
  await sleep(800);
  n = await notice(".chat-page");
  check("[mobile] still shown when sending fails", good(n), JSON.stringify(n));
  await t("btn('End Chat')");
  await page.waitFor("document.querySelector('.overlay')", 20000);
  n = await notice(".overlay");
  check("[mobile] shown in the review-and-send dialog", good(n), JSON.stringify(n));
  await viewport(1280, 800, false);
  await sleep(200);
  n = await notice(".overlay");
  check("[desktop] shown in the review-and-send dialog", good(n), JSON.stringify(n));

  // ---------- voice screen, and other languages ----------
  await block(false);
  await page.eval("sessionStorage.clear()");
  await openVoice();
  for (const [label, w, h, mobile] of [["desktop", 1280, 800, false], ["mobile", 360, 640, true]]) {
    await viewport(w, h, mobile);
    await sleep(200);
    n = await notice(".voice-screen");
    check(`[${label}] shown on the voice screen`, good(n) && !n.overflow, JSON.stringify(n));
  }
  await page.eval("window.__t.set(document.querySelector('.lang-switch select'), 'ur')");
  await sleep(500);
  n = await notice(".voice-screen");
  const dir = await page.eval("({page: document.documentElement.dir, notice: document.querySelector('[data-testid=emergency-notice]').dir})");
  check("shown in English, left to right, while the page is in Urdu (no unreviewed translation)", good(n) && dir.page === "rtl" && dir.notice === "ltr", JSON.stringify(dir));
} catch (e) {
  check("script completed", false, e.message);
} finally {
  await page.close();
  const failed = results.filter((r) => !r.ok).length;
  console.log(`${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
}
