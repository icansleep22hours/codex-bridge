import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../server/next_step.html", import.meta.url), "utf8");
const script = source.match(/<script>([\s\S]*?)<\/script>/)[1];
const messages = [];
const listeners = new Map();
const parent = { postMessage: (data) => messages.push(data) };
const elements = Object.fromEntries(["card", "title", "summary", "recommend", "status"].map((id) => [
  id, {
    hidden: id === "card" || id === "title",
    getBoundingClientRect: () => ({ height: 100 }),
    addEventListener: (_, callback) => listeners.set(id, callback),
  },
]));
runInNewContext(script, {
  document: { getElementById: (id) => elements[id] },
  window: { parent, addEventListener: (event, callback) => listeners.set(event, callback) },
});

const receive = (payload, origin = parent) => listeners.get("message")({
  source: origin,
  data: { jsonrpc: "2.0", ...payload },
});
assert.equal(messages[0].method, "ui/initialize");
receive({ id: 1, result: { protocolVersion: "2026-01-26" } });
const session = "codex://threads/11111111-1111-4111-8111-111111111111";
const result = {
  method: "ui/notifications/tool-result",
  params: {
    structuredContent: {
      project: "example-project",
      session,
      title: "集成测试",
      summary: "<img src=x onerror=alert(1)>",
      archived: false,
    },
  },
};
receive(result, {});
assert.equal(elements.card.hidden, true);
receive({ ...result, params: { structuredContent: { session: { codex_link: session } } } });
assert.equal(elements.card.hidden, true);
receive({ ...result, params: { structuredContent: {
  next_step_action: {
    project: "example-project", session, title: "集成测试", archived: false,
  },
} } });
assert.equal(elements.card.hidden, false);
assert.equal(elements.summary.hidden, true);
receive(result);
assert.equal(elements.summary.hidden, false);
assert.equal(elements.summary.textContent, "<img src=x onerror=alert(1)>");
await listeners.get("recommend")();
await listeners.get("recommend")();
const sent = messages.filter((message) => message.method === "ui/message");
assert.equal(sent.length, 1);
assert.equal(sent[0].params.role, "user");
assert.equal(sent[0].params.content[0].type, "text");
assert.ok(sent[0].params.content[0].text.includes(session));
assert.ok(sent[0].params.content[0].text.includes("最初目标"));
assert.ok(sent[0].params.content[0].text.includes("等待我另行确认"));
assert.ok(!sent[0].params.content[0].text.includes("onerror"));
assert.ok(!messages.some((message) => message.method === "tools/call"));
receive({ id: sent[0].id, result: {} });
assert.equal(elements.status.textContent, "已在当前 Chat 请求下一步建议。");
console.log("Passed: widget renders, holds target, and sends only one advice request to Chat.");
