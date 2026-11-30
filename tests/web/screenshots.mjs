// Takes the README screenshots from the LIVE site with the installed Google Chrome (headless).
//   cd tests/web && npm install && CHIEF_URL=https://<cloudfront-domain> node screenshots.mjs
// It types real messages (about 5), waits about 25 s between them (the Bedrock quota is 10 calls/minute), checks the
// page text before each picture, and writes docs/screenshots/*.png. Tasks use future due dates, so no email is sent.
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import puppeteer from "puppeteer-core";

const URL_ = (process.env.CHIEF_URL || "").replace(/\/$/, "");
const CHROME = process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const OUT = new URL("../../docs/screenshots/", import.meta.url).pathname;
const PACE_MS = 25_000;
const run = Date.now().toString(36).slice(-4);
const only = (process.env.ONLY || "1,2,3").split(","); // e.g. ONLY=1 retakes just the first picture
assert.ok(URL_, "set CHIEF_URL to the website address");
mkdirSync(OUT, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const browser = await puppeteer.launch({ executablePath: CHROME, headless: true });
let lastSent = 0;

async function openPage(user) {
  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 760, deviceScaleFactor: 2 });
  await page.setCacheEnabled(false);
  await page.goto(URL_, { waitUntil: "networkidle0" });
  await page.type("#user", user);
  await page.keyboard.press("Tab"); // the page switches to this user on "change"
  await sleep(1500);
  return page;
}

async function say(page, text) {
  const wait = lastSent + PACE_MS - Date.now();
  if (wait > 0) await sleep(wait);
  lastSent = Date.now();
  const before = await page.$$eval(".msg.assistant, .msg.error", (n) => n.length);
  await page.type("#msg", text);
  await page.keyboard.press("Enter");
  await page.waitForFunction(
    (n) => document.querySelectorAll(".msg.assistant, .msg.error").length > n && !document.querySelector(".dots"),
    { timeout: 60_000 }, before);
  await sleep(1200); // let the tasks panel refresh
  return page.$$eval(".msg.assistant .bubble, .msg.error .bubble", (n) => n.at(-1).textContent);
}

async function shot(page, name) {
  // The chat area scrolls on the real page. Make it taller here so the whole conversation is visible in the picture.
  await page.addStyleTag({ content: "#log { height: 640px !important; }" });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${OUT}${name}.png`, fullPage: true });
  console.log(`saved docs/screenshots/${name}.png`);
  await page.close();
}

let page, reply;

// 1. The fresher fact wins, with a note
if (only.includes("1")) {
page = await openPage(`demo-ravi-${run}`);
await say(page, "Ravi's office is in Pune.");
await say(page, "Update: Ravi moved to Mumbai.");
reply = await say(page, "Where is Ravi based?");
console.log("  reply:", reply.slice(0, 100));
assert.match(reply, /Mumbai/);
assert.match(reply, /Pune/);
assert.match(await page.$eval("#log", (n) => n.textContent), /long_term/);
await shot(page, "01-fresher-fact-wins");
}

// 2. No record: it does not invent an answer
if (only.includes("2")) {
page = await openPage(`demo-miss-${run}`);
reply = await say(page, "What's Ravi's phone number?");
console.log("  reply:", reply.slice(0, 100));
assert.match(reply, /no record/i);
await shot(page, "02-no-record-yet");
}

// 3. A task appears in the panel
if (only.includes("3")) {
page = await openPage(`demo-trip-${run}`);
reply = await say(page, "Track two tasks for my Delhi trip: book the flight and book a hotel, both due 2026-12-20.");
console.log("  reply:", reply.slice(0, 100));
const tasks = await page.$eval("#tasks", (n) => n.textContent);
console.log("  tasks panel:", tasks.slice(0, 100));
assert.match(tasks, /flight/i);
assert.match(tasks, /hotel/i);
await shot(page, "03-tasks-panel");
}

await browser.close();
