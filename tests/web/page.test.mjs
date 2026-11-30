// Behaviour tests for web/index.html (jsdom, no network, no browser).
// Run:  cd tests/web && npm install && npm test
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { JSDOM } from "jsdom";

const HTML = readFileSync(new URL("../../web/index.html", import.meta.url), "utf8");
const tick = (ms = 0) => new Promise((r) => setTimeout(r, ms));

/** Load the page with a scripted fetch. handlers: { chat(body)->output, tasks(user)->[...] } */
async function load({ chat, tasks } = {}) {
  const calls = [];
  const dom = new JSDOM(HTML, {
    runScripts: "dangerously",
    pretendToBeVisual: true,
    url: "https://app.test/",
    beforeParse(window) {
      window.fetch = async (url, init = {}) => {
        const u = new URL(url, "https://app.test");
        if (u.pathname === "/api/tasks") {
          const user = u.searchParams.get("user_id");
          calls.push({ path: u.pathname, user });
          const list = tasks ? await tasks(user) : [];
          return { ok: true, status: 200, json: async () => ({ user_id: user, tasks: list }) };
        }
        const body = JSON.parse(init.body);
        calls.push({ path: u.pathname, ...body });
        const out = await (chat ? chat(body) : { reply: "ok", memory_used: ["long_term"] });
        if (out instanceof Error) return { ok: false, status: out.status ?? 500, json: async () => ({}) };
        // The chat Lambda returns the reply JSON directly; invalid input is HTTP 400.
        const status = out.invalid ? 400 : 200;
        return { ok: status === 200, status, json: async () => out };
      };
    },
  });
  await tick();
  const { document } = dom.window;
  const $ = (id) => document.getElementById(id);
  const setUser = (value) => {
    $("user").value = value;
    $("user").dispatchEvent(new dom.window.Event("change", { bubbles: true }));
  };
  const send = async (message) => {
    $("msg").value = message;
    $("chat").dispatchEvent(new dom.window.Event("submit", { bubbles: true, cancelable: true }));
    await tick(5);
  };
  const log = () => $("log").textContent;
  return { dom, document, $, calls, setUser, send, log, window: dom.window };
}

test("switching user id clears the other user's conversation from the screen", async () => {
  const p = await load({ chat: async (b) => ({ reply: `reply for ${b.user_id}`, memory_used: ["long_term"] }) });
  p.setUser("test3");
  await p.send("hello from test3");
  assert.match(p.log(), /hello from test3/);
  assert.match(p.log(), /reply for test3/);

  p.setUser("test4");
  assert.doesNotMatch(p.log(), /test3's|hello from test3|reply for test3/);
  assert.match(p.log(), /No messages for .test4. on this page yet/);

  p.setUser("test3"); // switching back shows that user's own chat again
  assert.match(p.log(), /hello from test3/);
});

test("a reply that arrives after switching user is not shown to the new user", async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const p = await load({ chat: async (b) => { await gate; return { reply: `late reply for ${b.user_id}`, memory_used: [] }; } });
  p.setUser("test3");
  await p.send("slow question");
  p.setUser("test4");
  release();
  await tick(20);
  assert.doesNotMatch(p.log(), /late reply for test3|slow question/);
  p.setUser("test3");
  assert.match(p.log(), /late reply for test3/);
});

test("every request is sent with the user id shown in the box", async () => {
  const p = await load();
  p.setUser("alice");
  await p.send("one");
  p.setUser("bob");
  await p.send("two");
  const chats = p.calls.filter((c) => c.path === "/api/chat");
  assert.deepEqual(chats.map((c) => [c.user_id, c.message]), [["alice", "one"], ["bob", "two"]]);
});

test("an invalid user id blocks sending and shows a message", async () => {
  const p = await load();
  p.setUser("bad id");
  assert.match(p.$("user-error").textContent, /letters, digits/);
  assert.equal(p.$("user").getAttribute("aria-invalid"), "true");
  await p.send("hi");
  assert.equal(p.calls.filter((c) => c.path === "/api/chat").length, 0);
});

test("with no user id, sending is blocked", async () => {
  const p = await load();
  await p.send("hi");
  assert.equal(p.calls.filter((c) => c.path === "/api/chat").length, 0);
  assert.match(p.$("user-error").textContent, /Enter a user id/);
});

test("replies render as safe text: bold and lists work, HTML and scripts do not", async () => {
  const evil = "**Mumbai** (updated from Pune)\n- first\n- <img src=x onerror=alert(1)>\n<script>window.hacked=1</script>";
  const p = await load({ chat: async () => ({ reply: evil, memory_used: ["long_term"] }) });
  p.setUser("u1");
  await p.send("where?");
  const bubble = p.document.querySelector(".assistant .bubble");
  assert.equal(bubble.querySelector("strong").textContent, "Mumbai");
  assert.equal(bubble.querySelectorAll("li").length, 2);
  assert.equal(bubble.querySelector("img"), null);
  assert.equal(bubble.querySelector("script"), null);
  assert.equal(p.window.hacked, undefined);
  assert.match(bubble.textContent, /<img src=x onerror=alert\(1\)>/);
});

test("the page never uses innerHTML", () => {
  assert.doesNotMatch(HTML, /innerHTML|outerHTML|insertAdjacentHTML|document\.write/);
});

test("memory tags show type and hit/miss status, and escalation", async () => {
  const p = await load({
    chat: async () => ({ reply: "No record yet.", memory_used: ["long_term", "tasks"],
                         memory_status: { long_term: "miss", tasks: "hit" }, tools_called: ["save_fact"], escalated: true }),
  });
  p.setUser("u1");
  await p.send("phone?");
  const chips = [...p.document.querySelectorAll(".assistant .chip")].map((c) => [c.textContent, c.className]);
  assert.deepEqual(chips.map((c) => c[0]), ["long_term \u00b7 miss", "tasks \u00b7 hit", "save_fact", "escalated"]);
  assert.match(chips[0][1], /miss/);
  assert.match(chips[1][1], /hit/);
});

test("degraded and invalid replies are styled as errors; HTTP errors become friendly messages", async () => {
  const degraded = await load({ chat: async () => ({ reply: "Sorry, I couldn't complete that.", degraded: true }) });
  degraded.setUser("u1");
  await degraded.send("x");
  assert.ok(degraded.document.querySelector(".msg.error"));

  const throttled = await load({ chat: async () => Object.assign(new Error("429"), { status: 429 }) });
  throttled.setUser("u1");
  await throttled.send("x");
  assert.match(throttled.log(), /Too many requests/);
  assert.equal(throttled.$("send").disabled, false); // can retry
});

test("Enter sends, Shift+Enter does not", async () => {
  const p = await load();
  p.setUser("u1");
  p.$("msg").value = "via enter";
  p.$("msg").dispatchEvent(new p.window.KeyboardEvent("keydown", { key: "Enter", shiftKey: true, bubbles: true, cancelable: true }));
  await tick(5);
  assert.equal(p.calls.filter((c) => c.path === "/api/chat").length, 0);
  p.$("msg").dispatchEvent(new p.window.KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
  await tick(5);
  assert.equal(p.calls.filter((c) => c.path === "/api/chat").length, 1);
});

test("messages are oldest first, and the send button is disabled while waiting", async () => {
  let release;
  const gate = new Promise((r) => { release = r; });
  const p = await load({ chat: async () => { await gate; return { reply: "second", memory_used: [] }; } });
  p.setUser("u1");
  await p.send("first");
  assert.equal(p.$("send").disabled, true);
  assert.ok(p.document.querySelector(".dots"));
  release();
  await tick(20);
  assert.equal(p.$("send").disabled, false);
  const order = [...p.document.querySelectorAll(".msg .bubble")].map((b) => b.textContent);
  assert.deepEqual(order, ["first", "second"]);
});

test("tasks panel follows the active user and ignores stale responses", async () => {
  let releaseSlow;
  const slow = new Promise((r) => { releaseSlow = r; });
  const p = await load({
    tasks: async (user) => {
      if (user === "slow") { await slow; return [{ title: "SLOW TASK", status: "open", due_at: "2026-12-01" }]; }
      return [{ title: `${user} task`, status: "blocked", due_at: "2026-12-02" }];
    },
  });
  p.setUser("slow");
  p.setUser("fast");
  await tick(5);
  releaseSlow();
  await tick(20);
  const text = p.$("tasks").textContent;
  assert.match(text, /fast task/);
  assert.doesNotMatch(text, /SLOW TASK/);
  assert.ok(p.document.querySelector(".badge.blocked"));
});


test("there are no example prompt suggestions on the page", async () => {
  const p = await load();
  assert.equal(p.document.querySelectorAll(".example, .examples").length, 0);
  assert.doesNotMatch(p.document.body.textContent, /Where is Ravi based\?/);
});

test("invalid input from the server (HTTP 400) shows the friendly message, not a crash", async () => {
  const p = await load({ chat: async () => ({ invalid: true, reply: "Invalid input. Please send a user id and a message." }) });
  p.setUser("u1");
  await p.send("x");
  assert.ok(p.document.querySelector(".msg.error"));
  assert.match(p.log(), /Invalid input/);
});

test("a server crash (HTTP 502) becomes a friendly error and sending works again", async () => {
  const p = await load({ chat: async () => Object.assign(new Error("502"), { status: 502 }) });
  p.setUser("u1");
  await p.send("x");
  assert.match(p.log(), /The server had a problem \(502\)/);
  assert.equal(p.$("send").disabled, false);
});
