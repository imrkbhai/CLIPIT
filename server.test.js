const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const { EventEmitter } = require("node:events");
const { createServer, lazyProcess } = require("./server");

test("serves the dashboard and its assets", async (t) => {
  const server = createServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve());
  }));
  const address = server.address();
  const baseUrl = `http://127.0.0.1:${address.port}`;

  const [page, missing] = await Promise.all([
    fetch(baseUrl),
    fetch(`${baseUrl}/missing.js`)
  ]);

  assert.equal(page.status, 200);
  const html = await page.text();
  assert.match(html, /CLIPIT/);
  assert.doesNotMatch(html, /InstaPilot/);
  const scripts = [...html.matchAll(/<script src="([^"]+)"/g)].map((match) => match[1]);
  assert.ok(scripts.length > 1);
  for (const script of scripts) {
    const response = await fetch(`${baseUrl}${script}`);
    assert.equal(response.status, 200, script);
    assert.match(response.headers.get("content-type"), /javascript/);
  }
  assert.equal(missing.status, 404);
});

test("proxies Clip Studio API calls without accepting cross-origin writes", async (t) => {
  const forwarded = [];
  const backend = http.createServer((request, response) => {
    let body = "";
    request.setEncoding("utf8");
    request.on("data", (chunk) => { body += chunk; });
    request.on("end", () => {
      forwarded.push({
        method: request.method,
        path: request.url,
        host: request.headers.host,
        origin: request.headers.origin,
        body
      });
      response.writeHead(200, { "Content-Type": "application/json" });
      response.end(JSON.stringify({ ok: true }));
    });
  });
  await new Promise((resolve) => backend.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve, reject) => {
    backend.close((error) => error ? reject(error) : resolve());
  }));

  const server = createServer({ backendPort: backend.address().port });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve());
  }));
  const baseUrl = `http://127.0.0.1:${server.address().port}`;

  const get = await fetch(`${baseUrl}/api/clipper/jobs`);
  assert.equal(get.status, 200);
  assert.deepEqual(await get.json(), { ok: true });

  const post = await fetch(`${baseUrl}/api/clipper/jobs`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Origin: baseUrl
    },
    body: JSON.stringify({ mode: "video" })
  });
  assert.equal(post.status, 200);
  assert.deepEqual(await post.json(), { ok: true });

  const rejected = await fetch(`${baseUrl}/api/clipper/jobs`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Origin: "http://example.invalid"
    },
    body: JSON.stringify({ mode: "video" })
  });
  assert.equal(rejected.status, 403);
  assert.equal(forwarded.length, 2);
  assert.equal(forwarded[0].path, "/api/jobs");
  assert.equal(forwarded[1].host, `127.0.0.1:${backend.address().port}`);
  assert.equal(forwarded[1].origin, `http://127.0.0.1:${backend.address().port}`);
  assert.deepEqual(JSON.parse(forwarded[1].body), { mode: "video" });
});

test("proxies the AgentBhai dashboard and rejects cross-origin form posts", async (t) => {
  const forwarded = [];
  const agent = http.createServer((request, response) => {
    forwarded.push({ method: request.method, path: request.url, host: request.headers.host });
    response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    response.end("<h1>AgentBhai</h1>");
  });
  await new Promise((resolve) => agent.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve, reject) => {
    agent.close((error) => error ? reject(error) : resolve());
  }));

  const server = createServer({ agentPort: agent.address().port });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve());
  }));
  const baseUrl = `http://127.0.0.1:${server.address().port}`;

  const page = await fetch(`${baseUrl}/dashboard/clipit?msg=hi`);
  assert.equal(page.status, 200);
  assert.match(await page.text(), /AgentBhai/);

  const rejected = await fetch(`${baseUrl}/dashboard/clipit/action`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", Origin: "http://example.invalid" },
    body: "action=learn"
  });
  assert.equal(rejected.status, 403);
  assert.equal(forwarded.length, 1);
  assert.equal(forwarded[0].path, "/dashboard/clipit?msg=hi");
  assert.equal(forwarded[0].host, `127.0.0.1:${agent.address().port}`);
});

test("serves the AgentBhai Hub under /hub with the prefix removed", async (t) => {
  const forwarded = [];
  const hub = http.createServer((request, response) => {
    forwarded.push({ method: request.method, path: request.url });
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end("{}");
  });
  await new Promise((resolve) => hub.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve, reject) => {
    hub.close((error) => error ? reject(error) : resolve());
  }));

  const server = createServer({ hubPort: hub.address().port });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve, reject) => {
    server.close((error) => error ? reject(error) : resolve());
  }));
  const baseUrl = `http://127.0.0.1:${server.address().port}`;

  const redirect = await fetch(`${baseUrl}/hub`, { redirect: "manual" });
  assert.equal(redirect.status, 302);
  assert.equal(redirect.headers.get("location"), "/hub/");

  assert.equal((await fetch(`${baseUrl}/hub/api/inbox`)).status, 200);
  const put = await fetch(`${baseUrl}/hub/api/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", Origin: baseUrl },
    body: "{}"
  });
  assert.equal(put.status, 200);
  const rejected = await fetch(`${baseUrl}/hub/api/settings`, {
    method: "PUT",
    headers: { "Content-Type": "application/json", Origin: "http://example.invalid" },
    body: "{}"
  });
  assert.equal(rejected.status, 403);
  assert.deepEqual(forwarded, [{ method: "GET", path: "/api/inbox" }, { method: "PUT", path: "/api/settings" }]);
});

test("serves the Automation Agent under /automation with PATCH and DELETE", async (t) => {
  const forwarded = [];
  const agent = http.createServer((request, response) => {
    forwarded.push({ method: request.method, path: request.url });
    response.writeHead(200, { "Content-Type": "application/json" });
    response.end("{}");
  });
  await new Promise((resolve) => agent.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve) => agent.close(resolve)));
  const server = createServer({ automationPort: agent.address().port });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const baseUrl = `http://127.0.0.1:${server.address().port}`;

  const redirect = await fetch(`${baseUrl}/automation`, { redirect: "manual" });
  assert.equal(redirect.headers.get("location"), "/automation/");
  assert.equal((await fetch(`${baseUrl}/automation/api/dashboard`)).status, 200);
  for (const method of ["PATCH", "DELETE"]) {
    const response = await fetch(`${baseUrl}/automation/api/content/p1/schedule`, { method, headers: { Origin: baseUrl } });
    assert.equal(response.status, 200);
  }
  const rejected = await fetch(`${baseUrl}/automation/api/content/p1/schedule`, {
    method: "DELETE", headers: { Origin: "http://example.invalid" }
  });
  assert.equal(rejected.status, 403);
  assert.deepEqual(forwarded.map((r) => `${r.method} ${r.path}`),
    ["GET /api/dashboard", "PATCH /api/content/p1/schedule", "DELETE /api/content/p1/schedule"]);
});

test("starts a lazy helper once on first use and reuses it", async (t) => {
  const probe = http.createServer();
  await new Promise((resolve) => probe.listen(0, "127.0.0.1", resolve));
  const port = probe.address().port;
  await new Promise((resolve) => probe.close(resolve));

  let starts = 0;
  let helper = null;
  t.after(() => helper && new Promise((resolve) => helper.close(resolve)));
  const service = lazyProcess("test helper", port, () => {
    starts += 1;
    const child = new EventEmitter();
    child.exitCode = null;
    child.kill = () => {};
    setTimeout(() => { helper = http.createServer().listen(port, "127.0.0.1"); }, 300);
    return child;
  });

  assert.deepEqual(await Promise.all([service.ensure(), service.ensure()]), [true, true]);
  assert.equal(await service.ensure(), true);
  assert.equal(starts, 1);
});

test("keeps waiting for a slow helper instead of starting a second copy", async (t) => {
  const probe = http.createServer();
  await new Promise((resolve) => probe.listen(0, "127.0.0.1", resolve));
  const port = probe.address().port;
  await new Promise((resolve) => probe.close(resolve));

  let starts = 0;
  let helper = null;
  t.after(() => helper && new Promise((resolve) => helper.close(resolve)));
  const service = lazyProcess("slow helper", port, () => {
    starts += 1;
    const child = new EventEmitter();
    child.exitCode = null;
    child.kill = () => {};
    setTimeout(() => { helper = http.createServer().listen(port, "127.0.0.1"); }, 700);
    return child;
  }, 300);

  assert.equal(await service.ensure(), false);
  assert.equal(await service.ensure(), true);
  assert.equal(starts, 1);
});
