// End to end (synthetic data only): the patient intake screens fit narrow phones and the desktop.
// Set E2E_SHOTS to a folder to also save screenshots for a human look.
import { writeFileSync } from "node:fs";
import { launch, sleep } from "./cdp.mjs";

const [, , BROWSER] = process.argv;
const APP = process.env.E2E_APP || "http://127.0.0.1:5173/";
const API = process.env.E2E_API || "http://127.0.0.1:8000/api";
const results = [];
const check = (name, ok, extra = "") => { results.push({ name, ok }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${extra ? "  — " + String(extra).slice(0, 300) : ""}`); };
const page = await launch({ browser: BROWSER });
const t = (js) => page.eval(`window.__t.${js}`);
const stamp = Date.now().toString().slice(-7);
const SIZES = [["360", 360, 640, true], ["375", 375, 667, true], ["desktop", 1280, 800, false]];

const viewport = async (width, height, mobile) => {
  await page.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile });
  await sleep(250);
};
const shot = async (name) => {
  if (!process.env.E2E_SHOTS) return;
  const { data } = await page.send("Page.captureScreenshot", { format: "png" });
  writeFileSync(`${process.env.E2E_SHOTS}/${name}.png`, Buffer.from(data, "base64"));
};
// Boxes of visible elements, in viewport coordinates.
const measure = (scope) => page.eval(`(() => {
  const root = document.querySelector('${scope}');
  const box = (s) => { const e = root.querySelector(s); if (!e) return null; const r = e.getBoundingClientRect();
    return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height), r: Math.round(r.right), b: Math.round(r.bottom) }; };
  const sel = root.querySelector('header select') || document.querySelector('.lang-switch select');
  const text = document.createElement('canvas').getContext('2d');
  let selectNeeds = 0;
  if (sel) { text.font = getComputedStyle(sel).font; const s = getComputedStyle(sel);
    selectNeeds = Math.ceil(text.measureText(sel.options[sel.selectedIndex].text).width + parseFloat(s.paddingLeft) + parseFloat(s.paddingRight)); }
  return { vw: innerWidth, vh: innerHeight, overflow: document.documentElement.scrollWidth > innerWidth + 1,
    notice: box('[data-testid=emergency-notice]'), call: box('.emergency-call'), header: box('header'),
    endChat: box('header .btn'), select: box('header select'), selectNeeds,
    input: box('.sendline input'), send: box('.sendline button'), modal: box(':scope > section'),
    buttons: [...root.querySelectorAll(':scope > section .btn')].map(e => { const r = e.getBoundingClientRect(); return { y: Math.round(r.top), b: Math.round(r.bottom), r: Math.round(r.right) }; }),
    noticeText: root.querySelector('[data-testid=emergency-notice]')?.innerText || '',
    callFont: parseFloat(getComputedStyle(root.querySelector('.emergency-call') || root).fontSize) };
})()`);

const noticeOk = (m, label, limit) => {
  check(`[${label}] 112 is readable and tappable`, !!m.call && m.call.h >= 36 && m.callFont >= 14 && /112/.test(m.noticeText) && /Do not wait for HealthSpeak AI/.test(m.noticeText), JSON.stringify(m.call));
  check(`[${label}] the notice takes at most ${Math.round(limit * 100)}% of the height`, m.notice.h <= m.vh * limit, `${m.notice.h}px of ${m.vh}`);
  check(`[${label}] no sideways scrolling`, !m.overflow);
};

try {
  await page.goto(APP);
  const token = await page.eval(`(async () => {
    const consent = await (await fetch('${API}/consent/current?language=en')).json();
    const r = await fetch('${API}/patients/register', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
      full_name: 'E2E Layout ${stamp}', phone: '94${stamp}1', date_of_birth: '1990-01-01', gender: 'female',
      password: 'E2E-Layout-${stamp}', consent: { version: consent.version, granted: true, language: 'en' } }) });
    return (await r.json()).access_token; })()`);

  for (const [label, w, h, mobile] of SIZES) {
    // ---------- log-in and sign-up, as a visitor ----------
    await viewport(w, h, mobile);
    await page.goto(APP);
    await page.eval("sessionStorage.clear()");
    await page.goto(APP);
    await page.waitFor("document.querySelector('.landing')", 20000);
    await page.eval("[...document.querySelectorAll('button')].find(b => b.innerText.trim() === 'Log in').click()");
    await page.waitFor("document.querySelector('.auth-main')", 20000);
    let m = await measure(".auth-main");
    noticeOk(m, `${label} log-in`, 0.2);
    await shot(`${label}-login`);
    await t("btn('Sign up')");
    await page.waitFor("document.querySelector('form.signup')", 20000);
    await page.eval("window.scrollTo(0, 0)");
    m = await measure(".auth-main");
    noticeOk(m, `${label} sign-up`, 0.2);
    await shot(`${label}-signup`);

    // ---------- chat and review dialog, logged in ----------
    await page.eval(`sessionStorage.setItem('healthspeak.token', ${JSON.stringify(token)})`);
    await page.goto(APP);
    await page.waitFor("document.querySelector('.patient-layout') && window.__t.has('Start Text Chat')", 20000);
    await t("btn('Start Text Chat')");
    await page.waitFor("document.querySelector('.chat-page')", 20000);
    m = await measure(".chat-page");
    noticeOk(m, `${label} chat`, 0.2);
    check(`[${label} chat] the header is one tidy row`, m.header.h <= 90 && m.endChat.h <= 48 && m.endChat.r <= m.vw, JSON.stringify([m.header, m.endChat]));
    check(`[${label} chat] the language box is wide enough for its text`, m.select.w >= m.selectNeeds && m.select.r <= m.vw, `${m.select.w}px, needs ${m.selectNeeds}px`);
    check(`[${label} chat] message box and Send are on screen without scrolling`, m.input.b <= m.vh && m.send.b <= m.vh && m.send.r <= m.vw && m.send.w >= 36 && m.input.w >= m.vw * 0.55, JSON.stringify([m.input, m.send]));
    await shot(`${label}-chat`);
    await page.eval(`window.__t.set(document.querySelector('.sendline input'), 'LAYOUT${stamp} I have a mild cough since yesterday and a runny nose.')`);
    await page.eval("document.querySelector('.sendline button').click()");
    await page.waitFor("document.querySelectorAll('.message').length >= 3", 20000);
    await page.eval("window.scrollTo(0, document.documentElement.scrollHeight)");
    await sleep(300);
    m = await measure(".chat-page");
    check(`[${label} chat, after a reply] 112 and Send both reachable`, m.call.y >= 0 && m.call.b <= m.vh && m.send.b <= m.vh, JSON.stringify([m.call, m.send]));
    await shot(`${label}-chat-reply`);
    await t("btn('End Chat')");
    await page.waitFor("document.querySelector('.overlay > section')", 20000);
    await sleep(300);
    m = await measure(".overlay");
    check(`[${label} review] 112 visible when the dialog opens`, m.call.y >= 0 && m.call.b <= m.vh, JSON.stringify(m.call));
    check(`[${label} review] the dialog fits the width`, m.modal.x >= 0 && m.modal.r <= m.vw, JSON.stringify(m.modal));
    await shot(`${label}-review`);
    const reachable = await page.eval(`(() => { const b = [...document.querySelectorAll('.overlay .btn')]; const last = b[b.length - 1];
      last.scrollIntoView({ block: 'nearest' }); const r = last.getBoundingClientRect();
      return last.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); })()`);
    check(`[${label} review] the send button can be reached`, reachable);
  }

  // ---------- very short view, as with a phone keyboard open ----------
  await viewport(360, 360, true);
  await page.goto(APP);
  await page.waitFor("document.querySelector('.patient-layout') && window.__t.has('Start Text Chat')", 20000);
  await t("btn('Start Text Chat')");
  await page.waitFor("document.querySelector('.chat-page')", 20000);
  await sleep(1500); // let the earlier conversation load before scrolling to the message box
  await page.eval("document.querySelector('.sendline input').scrollIntoView({ block: 'end', behavior: 'instant' })");
  await sleep(400);
  const s = await measure(".chat-page");
  check("[360x360] 112 stays on screen, in a small notice", s.call.y >= 0 && s.call.b <= s.vh && s.notice.h <= s.vh * 0.2, JSON.stringify([s.call, s.notice]));
  check("[360x360] the message box is on screen and not covered by the notice", s.input.b <= s.vh && s.input.y >= s.notice.b, JSON.stringify([s.input, s.notice]));
  await shot("360x360-chat");
} catch (e) {
  check("script completed", false, e.message);
} finally {
  await page.close();
  const failed = results.filter((r) => !r.ok).length;
  console.log(`${results.length - failed}/${results.length} checks passed`);
  process.exit(failed ? 1 : 0);
}
