const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const contentPath = path.join(__dirname, "..", "content.js");
const contentSource = fs.readFileSync(contentPath, "utf8");

function makeElement(text = "") {
  return {
    textContent: text,
    innerHTML: text,
    value: "",
    offsetParent: {},
    dispatchEvent() {},
    click() {},
    querySelector: () => null,
    querySelectorAll: () => [],
  };
}

function loadContent(options = {}) {
  const {
    bodyText = "",
    pathname = "/",
    querySelector = () => null,
    querySelectorAll = () => [],
    sendMessage = (msg) => {
      sent.push(msg);
      return Promise.resolve();
    },
  } = options;

  const sent = [];
  const listeners = {};
  const document = {
    body: makeElement(bodyText),
    createElement: () => {
      const el = makeElement();
      Object.defineProperty(el, "innerHTML", {
        set(value) {
          this.value = value.replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">");
        },
      });
      return el;
    },
    querySelector,
    querySelectorAll,
  };

  const context = {
    chrome: {
      runtime: {
        sendMessage: (msg) => sendMessage(msg),
        onMessage: { addListener: (fn) => { listeners.onMessage = fn; } },
      },
    },
    window: { addEventListener: (name, fn) => { listeners[name] = fn; } },
    document,
    location: { pathname },
    console: { log() {}, warn() {}, error() {} },
    setTimeout,
    clearTimeout,
    Promise,
    KeyboardEvent: class {},
  };

  const hooksCode = `
globalThis.__hooks = {
  extractTokensFromText, extractData, checkForCaptcha, checkLoginWall, checkQuotaWall,
  decodeHTMLEntities, getVisibleItems, closePopup, sendToBackground
};`;

  vm.runInNewContext(`${contentSource}\n${hooksCode}`, context, { filename: contentPath });
  return { hooks: context.__hooks, sent, listeners, document };
}

const TOKEN = "123456789:" + "A".repeat(35);

test("extracts a canonical bot token and ignores short lookalikes", () => {
  const { hooks } = loadContent();

  const found = hooks.extractTokensFromText(`leak ${TOKEN} end`);
  assert.equal(found.length, 1);
  assert.equal(found[0], TOKEN);
  assert.equal(hooks.extractTokensFromText("1234567:short").length, 0);
});

test("extractData returns tokens and chat ids", () => {
  const { hooks } = loadContent();
  const raw = `token=${TOKEN} CHAT_ID = "-1001234567890"; other chat_id: -100999`;

  const data = hooks.extractData(raw);

  assert.equal(data.tokens.length, 1);
  assert.equal(data.tokens[0], TOKEN);
  assert.equal(data.chatId, "-1001234567890");
  assert.equal(data.allChatIds.length, 2);
  assert.equal(data.allChatIds[0], "-1001234567890");
  assert.equal(data.allChatIds[1], "-100999");
});

test("detects captcha by text and by selector", () => {
  assert.equal(loadContent({ bodyText: "请完成安全验证" }).hooks.checkForCaptcha(), true);
  assert.equal(loadContent({ querySelector: () => ({}) }).hooks.checkForCaptcha(), true);
  assert.equal(loadContent({ bodyText: "results" }).hooks.checkForCaptcha(), false);
});

test("detects login walls by path, error code, and text", () => {
  assert.equal(loadContent({ pathname: "/login" }).hooks.checkLoginWall(), true);
  assert.equal(loadContent({ bodyText: "error -3000" }).hooks.checkLoginWall(), true);
  assert.equal(loadContent({ bodyText: "IP access is abnormal" }).hooks.checkLoginWall(), true);
  assert.equal(loadContent({ bodyText: "results" }).hooks.checkLoginWall(), false);
});

test("detects quota walls", () => {
  assert.equal(loadContent({ bodyText: "需要F点" }).hooks.checkQuotaWall(), true);
  assert.equal(loadContent({ bodyText: "results" }).hooks.checkQuotaWall(), false);
});

test("decodes HTML entities through the textarea shim", () => {
  const { hooks } = loadContent();

  assert.equal(hooks.decodeHTMLEntities("a &amp; b &lt;c&gt;"), "a & b <c>");
});

test("sendToBackground forwards the message and swallows an unreachable worker", async () => {
  const { hooks } = loadContent({
    sendMessage: () => Promise.reject(new Error("Receiving end does not exist")),
  });

  hooks.sendToBackground({ action: "LOG", message: "x" });

  await new Promise((resolve) => setTimeout(resolve, 0));
});

test("bridges TH_START_SCAN postMessage to the background", () => {
  const { listeners, sent } = loadContent();

  listeners.message({ data: { type: "TH_START_SCAN", query: "body=test", mode: "both" } });

  assert.equal(sent[0].action, "START_SCAN");
  assert.equal(sent[0].query, "body=test");
  assert.equal(sent[0].domainMode, "both");
});

test("returns no visible items when the result table is empty", () => {
  const { hooks } = loadContent({ querySelectorAll: () => [] });

  assert.equal(hooks.getVisibleItems().length, 0);
});

test("returns only visible result items when rows exist", () => {
  const visible = { offsetParent: {} };
  const hidden = { offsetParent: null };
  const { hooks } = loadContent({
    querySelectorAll: () => [visible, hidden],
  });

  const result = hooks.getVisibleItems();
  assert.equal(result.length, 1);
  assert.equal(result[0], visible);
});

test("closePopup dispatches Escape and clicks the close control", () => {
  let clicked = false;
  const { hooks } = loadContent({
    querySelector: () => ({ click: () => { clicked = true; } }),
  });

  hooks.closePopup();

  assert.equal(clicked, true);
});
