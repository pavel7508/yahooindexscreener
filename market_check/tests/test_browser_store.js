// Run: node market_check/tests/test_browser_store.js
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const html = fs.readFileSync(path.join(__dirname, "../components/browser_store/index.html"), "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const currentKey = "marketcheck.watchlists.v2";
const legacyKey = "marketcheck.watchlist.v1";
function browser(initial = {}, blocked = false) {
  const storage = {...initial};
  let render;
  const messages = [];
  const parent = {postMessage: value => messages.push(value)};
  vm.runInNewContext(script, {
    window: {parent, addEventListener: (_, fn) => {render = fn;}},
    localStorage: {
      getItem(key) { if (blocked) throw Error("blocked"); return storage[key] ?? null; },
      setItem(key, value) { if (blocked) throw Error("blocked"); storage[key] = value; },
    },
  });
  return {
    render(state, session = "first") {render({source: parent, data: {type: "streamlit:render", args: {state, session}}});},
    values() {return messages.filter(m => m.type === "streamlit:setComponentValue").map(m => m.value);},
    storage,
  };
}
const first = browser({[legacyKey]: '["AAPL","BRK.B"]'});
first.render(null);
assert.equal(JSON.stringify(first.values()[0].state), '["AAPL","BRK.B"]');
assert.equal(first.storage[currentKey], undefined); // Never overwrite during initialization.
const state = {version: 2, active_id: "second", watchlists: [
  {id: "main", name: "My list", tickers: ["AAPL", "BRK.B"]},
  {id: "second", name: "Second", tickers: ["MSFT"]},
]};
first.render(state);
assert.equal(first.storage[legacyKey], '["AAPL","BRK.B"]'); // Keep original as a backup.
assert.equal(first.storage[currentKey], JSON.stringify(state));
assert.equal(first.values().length, 1); // No second rerun after saving server-owned state.
const count = first.values().length;
first.render(state);
assert.equal(first.values().length, count);
first.render(null, "reconnected");
assert.equal(first.values().at(-1).session, "reconnected");
assert.equal(JSON.stringify(first.values().at(-1).state), JSON.stringify(state));
const reopened = browser(first.storage);
reopened.render(null);
assert.equal(JSON.stringify(reopened.values()[0].state), JSON.stringify(state));
const empty = {version: 2, active_id: null, watchlists: []};
reopened.render(empty);
const reopenedEmpty = browser(reopened.storage);
reopenedEmpty.render(null);
assert.equal(reopenedEmpty.values()[0].state.watchlists.length, 0); // Do not re-migrate old backup.
const blocked = browser({}, true);
blocked.render(null);
assert.ok(blocked.values()[0].error);
blocked.render(state);
assert.ok(blocked.values().at(-1).error);
const corrupt = browser({[currentKey]: '{broken'});
corrupt.render(null);
assert.ok(corrupt.values()[0].error);
console.log("OK: legacy migration input, preserved backup, multiple lists, active tab restore, empty state, blocked/corrupt storage and rerun protection");
