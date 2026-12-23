"use strict";
// Every request the page makes goes through this file. It exists because the
// free host puts the server to sleep after a while without visitors, and the
// database sleeps too: the first request afterwards can take most of a minute,
// or be answered by the host's proxy with a 502 before the app is up.
//
// The rules, all provisional numbers (TIMING below):
//   - Every attempt has a time limit, so nothing waits for ever.
//   - A GET is safe to repeat, so it is retried with growing pauses until a
//     total budget is spent. A POST is sent ONCE: repeating it could create a
//     second account or save twice. (A caller may mark a POST as repeatable.)
//   - A failure is sorted into a `kind`, and the person is shown a sentence
//     written here or by our own server. The proxy's status text ("Bad
//     Gateway") and its HTML never reach the page.
//   - `slow` is called once when a call has taken longer than a few seconds,
//     so the page can say that the server is waking instead of looking stuck.
//
// Nothing in here touches the DOM. Everything it needs from the browser comes
// in through `env`, so tests/net_harness.js can run it under node with a fake
// clock and a fake fetch.
(function () {
  const TIMING = {
    slowAfter: 4000,        // a call still running after this is "slow"
    getTimeout: 20000,      // one attempt of a request that is retried
    postTimeout: 75000,     // one attempt of a request that is NOT retried: it must be allowed to outlast a wake
    budget: 75000,          // all attempts and pauses of one retried call together
    backoff: [1000, 2000, 4000, 8000],   // pause before retry 1, 2, 3, 4; then the last value again
    jitter: 0.2,            // each pause is stretched by up to this share, so tabs do not retry in step
    retryAfterMax: 10000,   // a Retry-After from the server is honoured up to this
    warmEvery: 600000,      // at most one warm-up request per this long
  };
  const TEXT = {
    offline: "You are offline. Your entries are still here; try again when you are connected.",
    unanswered: "The server did not answer. It may still be waking up; try again in a moment.",
    invalid: "Some of what was sent is not valid. Check the form and try again.",
  };
  // Kinds whose outcome is unknown: the request may or may not have reached the app.
  const UNSURE = ["network", "timeout", "waking"];

  function fail(kind, message, status) {
    const e = new Error(message);
    e.kind = kind;
    if (status) e.status = status;
    return e;
  }
  // The pause before retry number `n` (0 for the first retry).
  function backoff(n, random) {
    const base = TIMING.backoff[Math.min(n, TIMING.backoff.length - 1)];
    return Math.round(base * (1 + TIMING.jitter * random()));
  }
  // Retry-After in whole seconds -> milliseconds, capped. The date form is not used by our server.
  function retryAfter(value) {
    if (!/^\d{1,9}$/.test(String(value == null ? "" : value).trim())) return null;
    return Math.min(Number(value) * 1000, TIMING.retryAfterMax);
  }
  // FastAPI sends {detail: "text"} for our errors and {detail: [{msg, loc}]} for schema errors.
  // A schema error is written for a programmer ("Input should be less than or equal to 100000"),
  // so the person gets one plain sentence instead; the caller can read which fields were
  // refused from e.fields and say something better.
  const schemaFields = data => Array.isArray(data && data.detail) ? data.detail.map(x => String((x.loc || []).slice(-1))) : null;
  function detailText(data) {
    const d = data && data.detail;
    if (typeof d === "string" && d) return d;
    if (Array.isArray(d) && d.length) return TEXT.invalid;
    return "";
  }
  // What a reply that is not 2xx means. `data` is the parsed JSON body, or null
  // when the body was not JSON (the app always answers in JSON, a proxy does not).
  function classify(status, data, retryHeader) {
    const detail = detailText(data);
    let e;
    if (status === 401) e = fail("auth", detail || "You are not signed in.", status);
    else if (detail) e = fail("http", detail, status);                       // our own server said why
    else if (status >= 502) e = fail("waking", TEXT.unanswered, status);     // a proxy in front of an app that is not up
    else e = fail("http", `Something went wrong on the server, so this was not done (error ${status}). Try again in a moment.`, status);
    // 503 is our server's "try again shortly" (the database was asleep); a proxy's 502 to 504 means the app is not up yet.
    e.retry = e.kind === "waking" || status === 503;
    e.retryAfter = retryAfter(retryHeader);
    const fields = schemaFields(data);
    if (fields && fields.length) { e.schema = true; e.fields = fields; }
    // Next to its sentence our server may name the reason for the page to branch on: {code}, and for a
    // limit which one and how many seconds are left ({limit, retry_after}). Only our own JSON is read
    // for this, and only values of the expected type are carried.
    if (data && typeof data.code === "string") {
      e.code = data.code;
      if (typeof data.limit === "string") e.limit = data.limit;
      if (typeof data.retry_after === "number" && isFinite(data.retry_after) && data.retry_after >= 0) e.wait = data.retry_after;
    }
    return e;
  }

  function create(env) {
    env = env || {};
    const doFetch = env.fetch || ((url, init) => fetch(url, init));
    const later = env.setTimeout || ((fn, ms) => setTimeout(fn, ms));
    const cancel = env.clearTimeout || (id => clearTimeout(id));
    const now = env.now || (() => Date.now());
    const random = env.random || Math.random;
    const onLine = env.onLine || (() => typeof navigator === "undefined" || navigator.onLine !== false);
    // onOnline(fn) calls fn once when the browser is connected again, and returns a function that withdraws it.
    const onOnline = env.onOnline || (fn => { addEventListener("online", fn, {once: true}); return () => removeEventListener("online", fn); });
    let answered = now();   // when the server last answered anything: the page itself has just come from it
    let warmed = 0;

    const sleep = ms => new Promise(done => later(done, ms));
    // Resolves true when the connection is back, false when `ms` passed first.
    function online(ms) {
      return new Promise(done => {
        let off = () => {};
        const timer = later(() => { off(); done(false); }, ms);
        off = onOnline(() => { cancel(timer); done(true); });
      });
    }

    async function attempt(path, init, limit) {
      const ctl = new AbortController();
      let timedOut = false;
      const timer = later(() => { timedOut = true; ctl.abort(); }, limit);
      try {
        let r;
        try { r = await doFetch(path, Object.assign({signal: ctl.signal}, init)); }
        catch (err) {
          if (timedOut) throw fail("timeout", TEXT.unanswered);
          throw onLine() ? fail("network", TEXT.unanswered) : fail("offline", TEXT.offline);
        }
        let data = null;
        try { data = await r.json(); }
        catch (err) { if (timedOut) throw fail("timeout", TEXT.unanswered); }
        if (data !== null) answered = now();      // JSON means the app itself answered, whatever the status
        if (r.ok && data !== null) return data;
        if (r.ok) throw Object.assign(fail("waking", TEXT.unanswered, r.status), {retry: true});   // a 200 that is not ours
        throw classify(r.status, data, r.headers && r.headers.get ? r.headers.get("Retry-After") : null);
      } finally { cancel(timer); }
    }

    // request("/api/x")                      GET, retried
    // request("/api/x", {body: {...}})       POST with a JSON body, sent once
    // opts.retry    override: true lets a POST repeat (only for one that changes nothing when repeated)
    // opts.slow     called once if the call is still running after TIMING.slowAfter
    // opts.settled  called once when the call ends, either way
    // opts.budget   total time for a retried call, if less than the default
    async function request(path, opts) {
      opts = opts || {};
      const post = opts.body !== undefined;
      const retry = opts.retry === undefined ? !post : !!opts.retry;
      const init = post ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(opts.body)} : {};
      const budget = opts.budget || TIMING.budget;
      let started = now(), tries = 0, slowTimer = null;
      if (opts.slow) slowTimer = later(() => { slowTimer = null; opts.slow(); }, TIMING.slowAfter);
      try {
        for (;;) {
          // No connection: do not spend attempts on it. A request that is retried waits for the
          // connection (for one budget at most); one that is sent once fails at once, unsent.
          if (!onLine()) {
            if (!retry || !(await online(budget))) throw fail("offline", TEXT.offline);
            started = now(); tries = 0;
          }
          const left = budget - (now() - started);
          try { return await attempt(path, init, retry ? Math.max(1000, Math.min(TIMING.getTimeout, left)) : (opts.timeout || TIMING.postTimeout)); }
          catch (e) {
            if (!retry) throw e;
            if (e.kind === "offline") continue;                               // dropped mid-request: wait above
            if (!(e.retry || e.kind === "network" || e.kind === "timeout")) throw e;
            const pause = e.retryAfter != null ? e.retryAfter : backoff(tries, random);
            if (now() - started + pause >= budget) throw e;
            tries++;
            await sleep(pause);
          }
        }
      } finally {
        if (slowTimer !== null) cancel(slowTimer);
        if (opts.settled) opts.settled();
      }
    }

    // One quiet request that wakes the server and its database before the person
    // needs them. /healthz is public and answers yes or no, nothing else. Sent at
    // most once per TIMING.warmEvery, and only when the server has not answered
    // anything for that long (`force` skips the second test, not the first).
    function warm(force) {
      const t = now();
      if (!onLine() || (warmed && t - warmed < TIMING.warmEvery) || (!force && t - answered < TIMING.warmEvery)) return false;
      warmed = t;
      const ctl = new AbortController();
      const timer = later(() => ctl.abort(), TIMING.postTimeout);
      Promise.resolve().then(() => doFetch("/healthz", {signal: ctl.signal, cache: "no-store"}))
        .then(r => {
          if (r.ok) answered = now();
          // The answer's text is not needed. Dropping it tells the browser the
          // request is over, so it does not sit open as "still loading".
          if (r.body) r.body.cancel().catch(() => {});
        }, () => {})
        .then(() => cancel(timer));
      return true;
    }

    return {request, warm, idle: () => now() - answered};
  }

  const net = {create, classify, backoff, retryAfter, TIMING, TEXT, UNSURE};
  if (typeof module !== "undefined" && module.exports) module.exports = net;
  else window.prepgapNet = net;
})();
