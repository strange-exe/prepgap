"use strict";
// Runs prepgap/static/net.js under node with a fake clock, a fake fetch and a
// fake "online" switch: no network, no real waiting. Started by
// tests/test_net_js.py, which reads the one JSON line this prints:
// [{"name": ..., "ok": true|false, "error": "..."}].
const assert = require("node:assert/strict");
const path = require("node:path");
const net = require(path.join(__dirname, "..", "prepgap", "static", "net.js"));

// A world for one case. `script` is the list of answers the fake fetch gives, in
// order: {status, json, text, headers, after} answers after `after` ms,
// {reject: true, after} fails like a dropped connection, {hang: true} never answers.
function world(script) {
  let clock = 1000000, seq = 0, isOnline = true;
  const timers = new Map(), calls = [], waiters = new Set();
  const setT = (fn, ms) => { const id = ++seq; timers.set(id, {at: clock + ms, fn}); return id; };
  const clearT = id => { timers.delete(id); };
  const flush = () => new Promise(done => setImmediate(done));   // lets every pending promise step run
  // Move the clock forward, running each timer at its own time.
  async function advance(ms) {
    const end = clock + ms;
    for (;;) {
      await flush();
      let next = null;
      for (const [id, t] of timers) if (t.at <= end && (!next || t.at < next.t.at)) next = {id, t};
      if (!next) break;
      timers.delete(next.id); clock = Math.max(clock, next.t.at); next.t.fn();
    }
    clock = end;
    await flush();
  }
  function fetchFake(url, init) {
    const step = script.shift() || {hang: true};
    calls.push({url, method: (init && init.method) || "GET", at: clock, body: init && init.body});
    return new Promise((resolve, reject) => {
      if (init && init.signal) init.signal.addEventListener("abort", () => reject(new Error("aborted")));
      if (step.hang) return;
      setT(() => {
        if (step.reject) return reject(new TypeError("Failed to fetch"));
        const headers = step.headers || {};
        resolve({ok: step.status >= 200 && step.status < 300, status: step.status, statusText: "Proxy Status Text",
          headers: {get: name => (name in headers ? headers[name] : null)},
          json: () => step.json !== undefined ? Promise.resolve(step.json) : Promise.reject(new SyntaxError("not JSON"))});
      }, step.after || 0);
    });
  }
  const api = net.create({fetch: fetchFake, setTimeout: setT, clearTimeout: clearT, now: () => clock, random: () => 0,
    onLine: () => isOnline, onOnline: fn => { waiters.add(fn); return () => waiters.delete(fn); }});
  // Start a request and record how it ends, without awaiting it.
  function run(url, opts) {
    const out = {done: false, data: undefined, error: null, slow: 0, settled: 0};
    api.request(url, Object.assign({slow: () => out.slow++, settled: () => out.settled++}, opts))
      .then(d => { out.done = true; out.data = d; }, e => { out.done = true; out.error = e; });
    return out;
  }
  return {api, run, advance, calls, timers,
    online(v) { isOnline = v; if (v) for (const fn of [...waiters]) { waiters.delete(fn); fn(); } }};
}

const T = net.TIMING;
const cases = {
  async "a fast reply is returned and is never called slow"() {
    const w = world([{status: 200, json: {user: null}, after: 50}]);
    const r = w.run("/api/auth/me");
    await w.advance(60000);
    assert.deepEqual(r.data, {user: null});
    assert.equal(r.slow, 0); assert.equal(r.settled, 1); assert.equal(w.calls.length, 1);
    assert.equal(w.timers.size, 0);                       // no timer is left running
  },
  async "slow is called once after four seconds, however many retries follow"() {
    const w = world([{reject: true, after: 100}, {reject: true, after: 100}, {reject: true, after: 100}, {status: 200, json: {ok: 1}, after: 100}]);
    const r = w.run("/api/me/report");
    await w.advance(T.slowAfter - 1); assert.equal(r.slow, 0);
    await w.advance(2); assert.equal(r.slow, 1);
    await w.advance(60000);
    assert.equal(r.slow, 1); assert.equal(r.settled, 1); assert.deepEqual(r.data, {ok: 1});
  },
  async "a GET is retried after a dropped connection, a proxy 502 and our own 503"() {
    const w = world([{reject: true}, {status: 502, text: "<html>Bad Gateway</html>"},
      {status: 503, json: {detail: "The database is not reachable right now. Try again in a moment."}}, {status: 200, json: {ok: 1}}]);
    const r = w.run("/api/me/report");
    await w.advance(60000);
    assert.deepEqual(r.data, {ok: 1});
    assert.deepEqual(w.calls.map(c => c.at - w.calls[0].at), [0, 1000, 3000, 7000]);   // pauses of 1, 2 and 4 seconds
  },
  async "retries stop at the budget and the error is a sentence"() {
    const w = world(Array.from({length: 40}, () => ({status: 502, text: "Bad Gateway"})));
    const r = w.run("/api/auth/me");
    await w.advance(T.budget + 1000);
    assert.equal(r.done, true);
    assert.equal(r.error.kind, "waking"); assert.equal(r.error.status, 502);
    assert.equal(r.error.message, net.TEXT.unanswered);
    assert.ok(w.calls.length >= 8 && w.calls.length <= 14, String(w.calls.length));
    assert.ok(w.calls[w.calls.length - 1].at - w.calls[0].at < T.budget);
    const gaps = w.calls.slice(1).map((c, i) => c.at - w.calls[i].at);
    assert.deepEqual(gaps.slice(0, 5), [1000, 2000, 4000, 8000, 8000]);
    assert.equal(w.timers.size, 0);
  },
  async "the pause is stretched by at most a fifth"() {
    assert.equal(net.backoff(0, () => 0), 1000); assert.equal(net.backoff(0, () => 1), 1200);
    assert.equal(net.backoff(3, () => 0.5), 8800); assert.equal(net.backoff(99, () => 1), 9600);
  },
  async "Retry-After is honoured, up to ten seconds"() {
    assert.equal(net.retryAfter("5"), 5000); assert.equal(net.retryAfter("3600"), T.retryAfterMax);
    for (const bad of [null, "", "soon", "-1", "1.5", "Wed, 21 Oct 2026 07:28:00 GMT"]) assert.equal(net.retryAfter(bad), null);
    const down = {status: 503, json: {detail: "The database is not reachable right now."}, headers: {"Retry-After": "5"}};
    const w = world([down, Object.assign({}, down, {headers: {"Retry-After": "900"}}), {status: 200, json: {ok: 1}}]);
    const r = w.run("/api/me/report");
    await w.advance(30000);
    assert.deepEqual(r.data, {ok: 1});
    assert.deepEqual(w.calls.map(c => c.at - w.calls[0].at), [0, 5000, 15000]);
  },
  async "a 4xx or a 500 is not retried, and our own detail is the message"() {
    for (const [step, kind, message] of [
      [{status: 404, json: {detail: "Not found."}}, "http", "Not found."],
      [{status: 429, json: {detail: "Too many attempts."}, headers: {"Retry-After": "2"}}, "http", "Too many attempts."],
      [{status: 500, text: "Internal Server Error"}, "http", "Something went wrong on the server, so this was not done (error 500). Try again in a moment."],
      [{status: 401, json: {detail: "Sign in first."}}, "auth", "Sign in first."],
      [{status: 422, json: {detail: [{loc: ["body", "weeks"], msg: "must be a whole number"}]}}, "http", "Some of what was sent is not valid. Check the form and try again."],
    ]) {
      const w = world([step, {status: 200, json: {}}]);
      const r = w.run("/api/me/report");
      await w.advance(60000);
      assert.equal(w.calls.length, 1, message);
      assert.equal(r.error.kind, kind); assert.equal(r.error.message, message); assert.equal(r.error.status, step.status);
      // Only a schema error is marked as one, and it names the fields without showing the validator's text.
      assert.equal(r.error.schema === true, Array.isArray(step.json && step.json.detail), message);
      if (r.error.schema) assert.deepEqual(r.error.fields, ["weeks"]);
    }
  },
  async "a POST is sent exactly once, whatever goes wrong"() {
    for (const step of [{reject: true}, {status: 502, text: "Bad Gateway"}, {status: 503, json: {detail: "Busy."}, headers: {"Retry-After": "1"}}, {status: 504, text: ""}]) {
      const w = world([step, {status: 200, json: {}}]);
      const r = w.run("/api/auth/signup", {body: {username: "asha", password: "x"}});
      await w.advance(120000);
      assert.equal(w.calls.length, 1); assert.equal(w.calls[0].method, "POST");
      assert.equal(JSON.parse(w.calls[0].body).username, "asha");
      assert.equal(r.done, true); assert.ok(r.error);
    }
  },
  async "a POST marked repeatable follows the GET rules"() {
    const w = world([{status: 502, text: "Bad Gateway"}, {status: 200, json: {url: "https://example.test/"}}]);
    const r = w.run("/api/auth/google/start", {body: {}, retry: true});
    await w.advance(10000);
    assert.equal(w.calls.length, 2); assert.equal(w.calls[1].method, "POST");
    assert.equal(r.data.url, "https://example.test/");
  },
  async "a hung GET is aborted at the time limit and tried again"() {
    const w = world([{hang: true}, {status: 200, json: {ok: 1}}]);
    const r = w.run("/api/roles");
    await w.advance(T.getTimeout - 1); assert.equal(w.calls.length, 1);
    await w.advance(1002);
    assert.equal(w.calls.length, 2); assert.deepEqual(r.data, {ok: 1});
  },
  async "a hung POST ends as a timeout, not for ever"() {
    const w = world([{hang: true}]);
    const r = w.run("/api/me/skills", {body: {text: "Array x1"}});
    await w.advance(T.postTimeout - 1); assert.equal(r.done, false);
    await w.advance(2);
    assert.equal(r.done, true); assert.equal(r.error.kind, "timeout"); assert.equal(r.error.message, net.TEXT.unanswered);
    assert.equal(w.calls.length, 1); assert.equal(w.timers.size, 0);
  },
  async "a GET that hangs every time gives up within the budget"() {
    const w = world([]);
    const r = w.run("/api/auth/me");
    await w.advance(T.budget + 2000);
    assert.equal(r.done, true); assert.equal(r.error.kind, "timeout");
  },
  async "offline: a POST fails at once and is not sent"() {
    const w = world([{status: 200, json: {}}]);
    w.online(false);
    const r = w.run("/api/me/profile", {body: {}});
    await w.advance(10);
    assert.equal(w.calls.length, 0);
    assert.equal(r.error.kind, "offline"); assert.equal(r.error.message, net.TEXT.offline);
  },
  async "offline: a GET waits for the connection and then goes at once"() {
    const w = world([{status: 200, json: {ok: 1}}]);
    w.online(false);
    const r = w.run("/api/me/report");
    await w.advance(30000);
    assert.equal(w.calls.length, 0); assert.equal(r.done, false); assert.equal(r.slow, 1);
    w.online(true);
    await w.advance(10);
    assert.equal(w.calls.length, 1); assert.deepEqual(r.data, {ok: 1});
  },
  async "offline: a GET does not wait for ever"() {
    const w = world([]);
    w.online(false);
    const r = w.run("/api/me/report");
    await w.advance(T.budget + 10);
    assert.equal(r.error.kind, "offline"); assert.equal(w.calls.length, 0); assert.equal(w.timers.size, 0);
  },
  async "a connection lost during a POST is reported as offline"() {
    const w = world([{reject: true, after: 500}]);
    const r = w.run("/api/me/profile", {body: {}});
    await w.advance(100); w.online(false); await w.advance(1000);
    assert.equal(r.error.kind, "offline");
  },
  async "the proxy's status text and HTML never become the message"() {
    for (const status of [500, 502, 503, 504, 520, 404, 413]) {
      const w = world([{status, text: "<html><h1>Bad Gateway</h1></html>"}]);
      const r = w.run("/api/x", {body: {}});
      await w.advance(10);
      assert.ok(!/Proxy Status Text|Gateway|html/i.test(r.error.message), r.error.message);
      assert.equal(r.error.kind, status >= 502 ? "waking" : "http");
    }
    const refused = "Codeforces request failed: it does not know that handle. Check the spelling, then try again in a minute.";
    const e = net.classify(502, {detail: refused}, null);    // our own 502 (Codeforces refused) keeps its detail
    assert.equal(e.kind, "http"); assert.equal(e.message, refused); assert.equal(e.retry, false);
  },
  async "the reason our server names is carried to the page, and only from our own JSON"() {
    const limited = {detail: "LeetCode was asked for this account a moment ago.", code: "limited", limit: "cooldown", retry_after: 42};
    const w = world([{status: 429, json: limited, headers: {"Retry-After": "42"}}, {status: 200, json: {}}]);
    const r = w.run("/api/me/leetcode/import", {body: {username: "asha_lc"}});
    await w.advance(60000);
    assert.equal(w.calls.length, 1);                       // a POST, and a 429: sent once
    assert.equal(r.error.kind, "http"); assert.equal(r.error.message, limited.detail); assert.equal(r.error.status, 429);
    assert.equal(r.error.code, "limited"); assert.equal(r.error.limit, "cooldown"); assert.equal(r.error.wait, 42);
    // A failure of the lookup is a 502 with our sentence: it keeps its code and is not taken for a sleeping server.
    const refused = net.classify(502, {detail: "LeetCode refused the request from this server.", code: "refused"}, null);
    assert.equal(refused.kind, "http"); assert.equal(refused.code, "refused"); assert.equal(refused.retry, false);
    assert.equal(refused.limit, undefined); assert.equal(refused.wait, undefined);
    // No code, or values of the wrong type: nothing is carried.
    for (const body of [null, {detail: "Not found."}, {detail: "x", code: 7}, {detail: "x", code: ["refused"]}, {code: null}]) {
      const e = net.classify(404, body, null);
      assert.equal(e.code, undefined); assert.equal(e.limit, undefined); assert.equal(e.wait, undefined);
    }
    for (const bad of ["42", -1, NaN, Infinity, null, {}])
      assert.equal(net.classify(429, {detail: "x", code: "limited", limit: 3, retry_after: bad}, null).wait, undefined, String(bad));
    assert.equal(net.classify(429, {detail: "x", code: "limited", limit: 3, retry_after: 5}, null).limit, undefined);
    // A proxy page is not JSON, so it can name nothing: a 502 from it is still "waking".
    const proxy = net.classify(502, null, null);
    assert.equal(proxy.kind, "waking"); assert.equal(proxy.code, undefined);
  },
  async "a 200 that is not JSON is not taken for an answer"() {
    const w = world([{status: 200, text: "<html>waking</html>"}, {status: 200, json: {ok: 1}}]);
    const r = w.run("/api/auth/me");
    await w.advance(5000);
    assert.equal(w.calls.length, 2); assert.deepEqual(r.data, {ok: 1});
  },
  async "warm asks /healthz once, and only after ten idle minutes"() {
    const w = world([{status: 200, json: {ok: true}}, {status: 200, json: {ok: true}}, {status: 200, json: {user: null}}, {status: 200, json: {ok: true}}]);
    assert.equal(w.api.warm(), false);                      // the page has only just been served
    assert.equal(w.api.warm(true), true);                   // the landing page's one forced warm-up
    await w.advance(10);
    assert.deepEqual(w.calls.map(c => [c.url, c.method]), [["/healthz", "GET"]]);
    assert.equal(w.api.warm(true), false);                  // not twice
    await w.advance(T.warmEvery - 1000); assert.equal(w.api.warm(), false);
    await w.advance(2000); assert.equal(w.api.warm(), true);
    await w.advance(10); assert.equal(w.calls.length, 2);
    await w.advance(T.warmEvery / 2);
    w.run("/api/auth/me"); await w.advance(T.warmEvery / 2 + 10);
    assert.equal(w.api.warm(), false);                      // an ordinary answer five minutes ago: the server is awake
    w.online(false); await w.advance(T.warmEvery * 2); assert.equal(w.api.warm(), false);   // nothing is sent while offline
    assert.equal(w.timers.size, 0);
  },
  async "a failed warm-up is silent"() {
    const w = world([{reject: true}]);
    assert.equal(w.api.warm(true), true);
    await w.advance(100);
    assert.equal(w.timers.size, 0);
  },
};

(async () => {
  const results = [];
  for (const [name, fn] of Object.entries(cases)) {
    try { await fn(); results.push({name, ok: true}); }
    catch (e) { results.push({name, ok: false, error: String(e && e.stack || e)}); }
  }
  process.stdout.write(JSON.stringify(results) + "\n");
})();
