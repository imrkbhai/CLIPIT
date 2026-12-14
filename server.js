const http = require("node:http");
const net = require("node:net");
const fsSync = require("node:fs");
const fs = require("node:fs/promises");
const path = require("node:path");
const { spawn } = require("node:child_process");
const { createAuth } = require("./auth");

function loadEnvironmentFile() {
  const file = path.join(__dirname, ".env");
  if (!fsSync.existsSync(file)) return;
  const contents = fsSync.readFileSync(file, "utf8");
  for (const line of contents.split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/);
    if (!match || Object.prototype.hasOwnProperty.call(process.env, match[1])) continue;
    let value = match[2];
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    } else {
      value = value.replace(/\s+#.*$/, "").trim();
    }
    process.env[match[1]] = value;
  }
}

loadEnvironmentFile();

const publicFiles = new Map([
  ["/", ["index.html", "text/html; charset=utf-8"]],
  ["/index.html", ["index.html", "text/html; charset=utf-8"]],
  ["/styles.css", ["styles.css", "text/css; charset=utf-8"]],
  ["/js/core.js", ["js/core.js", "text/javascript; charset=utf-8"]],
  ["/js/pages-create.js", ["js/pages-create.js", "text/javascript; charset=utf-8"]],
  ["/js/pages-publish.js", ["js/pages-publish.js", "text/javascript; charset=utf-8"]],
  ["/js/pages-settings.js", ["js/pages-settings.js", "text/javascript; charset=utf-8"]],
  ["/js/actions.js", ["js/actions.js", "text/javascript; charset=utf-8"]],
  ["/js/main.js", ["js/main.js", "text/javascript; charset=utf-8"]],
  ["/login.html", ["login.html", "text/html; charset=utf-8"]],
  ["/login.js", ["login.js", "text/javascript; charset=utf-8"]]
]);

function sameOrigin(request) {
  const origin = request.headers.origin;
  if (!origin) return false;

  try {
    const parsedOrigin = new URL(origin);
    const local = ["127.0.0.1", "localhost", "::1"].includes(parsedOrigin.hostname);
    const configuredHosts = String(process.env.CLIPIT_ALLOWED_HOSTS || "").split(",").map((value) => value.trim());
    const allowed = local || configuredHosts.includes(parsedOrigin.host);
    const trustedProxy = process.env.CLIPIT_TRUST_PROXY === "true";
    const forwardedProtocol = trustedProxy ? String(request.headers["x-forwarded-proto"] || "").split(",")[0].toLowerCase() : "";
    const expectedProtocol = forwardedProtocol || (request.socket.encrypted ? "https" : "http");
    return allowed && ["http:", "https:"].includes(parsedOrigin.protocol)
      && parsedOrigin.protocol === `${expectedProtocol}:`
      && parsedOrigin.host === request.headers.host;
  } catch {
    return false;
  }
}

function proxyToClipper(request, response, backendPort, pathname, search) {
  const targetPath = pathname.startsWith("/api/clipper/")
    ? pathname.replace("/api/clipper", "/api")
    : pathname.replace("/clipper-media/", "/media/");
  const headers = { ...request.headers, host: `127.0.0.1:${backendPort}` };
  if (request.headers.origin) headers.origin = `http://127.0.0.1:${backendPort}`;

  const upstream = http.request({
    hostname: "127.0.0.1",
    port: backendPort,
    path: `${targetPath}${search}`,
    method: request.method,
    headers
  }, (upstreamResponse) => {
    response.writeHead(upstreamResponse.statusCode || 502, upstreamResponse.headers);
    upstreamResponse.pipe(response);
  });

  upstream.on("error", (error) => {
    console.error("Clip Studio backend request failed:", error.message);
    if (!response.headersSent) {
      response.writeHead(503, { "Content-Type": "application/json; charset=utf-8" });
      response.end(JSON.stringify({
        error: "Clip Studio backend is unavailable. Set up its Python environment and restart CLIPIT."
      }));
    }
  });
  request.pipe(upstream);
}

function proxyToAgentBhai(request, response, agentPort, targetPath = request.url) {
  const headers = { ...request.headers, host: `127.0.0.1:${agentPort}` };
  if (request.headers.origin) headers.origin = `http://127.0.0.1:${agentPort}`;
  const upstream = http.request({
    hostname: "127.0.0.1",
    port: agentPort,
    path: targetPath,
    method: request.method,
    headers
  }, (upstreamResponse) => {
    response.writeHead(upstreamResponse.statusCode || 502, upstreamResponse.headers);
    upstreamResponse.pipe(response);
  });
  upstream.on("error", (error) => {
    console.error("AgentBhai dashboard request failed:", error.message);
    if (!response.headersSent) {
      response.writeHead(503, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("AgentBhai is unavailable. Install it with: .venv-clipper\\Scripts\\python.exe -m pip install -e agentbhai, then restart CLIPIT.");
    }
  });
  request.pipe(upstream);
}

function portOpen(port) {
  return new Promise((resolve) => {
    const socket = net.connect(port, "127.0.0.1");
    socket.once("connect", () => { socket.destroy(); resolve(true); });
    socket.once("error", () => { socket.destroy(); resolve(false); });
  });
}

async function waitForPort(port, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await portOpen(port)) return true;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  return false;
}

// Starts a helper process on first use and reuses it (or one already listening on its port) afterwards.
// A slow start is never doubled: later calls keep waiting for the process already launched.
function lazyProcess(name, port, start, timeoutMs = 30000) {
  let child = null;
  let ready = null;
  return {
    ensure() {
      if (!ready) {
        ready = (async () => {
          if (await portOpen(port)) return true;
          if (!child) {
            const launched = start();
            child = launched;
            launched.on("error", (error) => console.error(`Could not start ${name}: ${error.message}`));
            launched.once("exit", () => {
              if (child === launched) child = null;
              ready = null;
            });
          }
          const up = await waitForPort(port, timeoutMs);
          if (!up) ready = null;
          return up;
        })();
      }
      return ready;
    },
    stop() {
      if (child && child.exitCode === null) child.kill();
    }
  };
}

function createServer(options = {}) {
  const backendPort = Number(options.backendPort || process.env.CLIPPER_DASHBOARD_PORT || 4174);
  const agentPort = Number(options.agentPort || process.env.AGENTBHAI_DASHBOARD_PORT || 4175);
  const hubPort = Number(options.hubPort || process.env.AGENTBHAI_HUB_PORT || 4176);
  const automationPort = Number(options.automationPort || process.env.AUTOMATION_PORT || 3456);
  const auth = createAuth(options.authOptions || {});
  let backendProcess = null;
  let agent = { ensure: async () => true, stop() {} };
  let hub = { ensure: async () => true, stop() {} };
  let automation = { ensure: async () => true, stop() {} };
  if (options.startBackend) {
    const localPython = process.platform === "win32"
      ? path.join(__dirname, ".venv-clipper", "Scripts", "python.exe")
      : path.join(__dirname, ".venv-clipper", "bin", "python");
    const python = process.env.CLIPPER_PYTHON
      || (require("node:fs").existsSync(localPython) ? localPython : process.platform === "win32" ? "python" : "python3");
    const agentWorkspace = process.env.AGENTBHAI_WORKSPACE || path.join(__dirname, "data", "agentbhai");
    const agentEnv = { ...process.env, PYTHONIOENCODING: "utf-8" };
    agent = lazyProcess("AgentBhai", agentPort, () => {
      if (!fsSync.existsSync(path.join(agentWorkspace, "AGENTS.md"))) {
        require("node:child_process").spawnSync(python, ["-m", "agentbhai", "init", agentWorkspace],
          { cwd: __dirname, stdio: "inherit", env: agentEnv });
      }
      return spawn(python, ["-m", "agentbhai", "dashboard", "--port", String(agentPort), "--workspace", agentWorkspace], {
        cwd: __dirname,
        stdio: "inherit",
        env: agentEnv
      });
    });
    hub = lazyProcess("AgentBhai Hub", hubPort, () => spawn(python, ["-m", "agentbhai.hub", "serve"], {
      cwd: __dirname,
      stdio: "inherit",
      env: {
        ...agentEnv,
        AGENTBHAI_HUB_PORT: String(hubPort),
        AGENTBHAI_HUB_WORKSPACE: agentWorkspace,
        AGENTBHAI_URL: `http://127.0.0.1:${agentPort}`,
        CLIPIT_ENGINE_URL: `http://127.0.0.1:${backendPort}`
      }
    }));
    if (["1", "true", "yes"].includes(String(process.env.AGENTBHAI_AUTOSTART || "").toLowerCase())) {
      agent.ensure();
      hub.ensure();
    }
    automation = lazyProcess("Automation Agent", automationPort, () => spawn(process.execPath, ["index.js"], {
      cwd: path.join(__dirname, "automation"),
      stdio: "inherit",
      env: { ...process.env, AUTOMATION_PORT: String(automationPort), AUTOMATION_HOST: "127.0.0.1", HOST: "127.0.0.1" }
    }), 120000);
    // The agent's scheduler (daily generation, publishing queue, analytics) only runs while it is up.
    if (["1", "true", "yes"].includes(String(process.env.AUTOMATION_AUTOSTART || "").toLowerCase())) {
      automation.ensure();
    }
    backendProcess = spawn(python, ["-m", "clipper.dashboard"], {
      cwd: __dirname,
      stdio: "inherit",
      env: {
        ...process.env,
        CLIPPER_DASHBOARD_PORT: String(backendPort),
        PYTHONIOENCODING: "utf-8"
      }
    });
    backendProcess.on("error", (error) => {
      console.error(`Could not start Clip Studio backend (${python}): ${error.message}`);
    });
    backendProcess.on("exit", (code, signal) => {
      if (code !== 0 && code !== null) {
        console.error(`Clip Studio backend exited with code ${code}.`);
      } else if (signal) {
        console.log(`Clip Studio backend stopped (${signal}).`);
      }
    });
  }

  const server = http.createServer(async (request, response) => {
    const url = new URL(request.url, "http://127.0.0.1");
    const isClipperApi = url.pathname.startsWith("/api/clipper/");
    const isClipperMedia = url.pathname.startsWith("/clipper-media/");

    if (url.pathname.startsWith("/api/auth/")) {
      try {
        await auth.handleApi(request, response, url.pathname);
      } catch (error) {
        console.error("Authentication request failed:", error);
        if (!response.headersSent) {
          response.writeHead(500, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
          response.end(JSON.stringify({ error: "Authentication service encountered an internal error." }));
        }
      }
      return;
    }

    if (auth.enabled && !auth.getSession(request)) {
      if (["/login.html", "/login.js", "/styles.css"].includes(url.pathname) && request.method === "GET") {
        const file = publicFiles.get(url.pathname);
        try {
          const body = await fs.readFile(path.join(__dirname, file[0]));
          response.writeHead(200, {
            "Content-Type": file[1],
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store"
          });
          response.end(body);
        } catch (error) {
          console.error(`Unable to serve ${file[0]}:`, error);
          response.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
          response.end("Unable to load the requested page.");
        }
        return;
      }
      if (request.method === "GET" && (url.pathname === "/" || url.pathname === "/index.html")) {
        response.writeHead(302, { Location: "/login.html", "Cache-Control": "no-store" });
        response.end();
        return;
      }
      response.writeHead(401, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
      response.end(JSON.stringify({ error: "Sign in to continue." }));
      return;
    }

    if (isClipperApi || isClipperMedia) {
      if (!["GET", "HEAD", "POST"].includes(request.method)) {
        response.writeHead(405, { "Content-Type": "application/json; charset=utf-8" });
        response.end(JSON.stringify({ error: "Method not allowed" }));
        return;
      }
      if (request.method === "POST" && !sameOrigin(request)) {
        response.writeHead(403, { "Content-Type": "application/json; charset=utf-8" });
        response.end(JSON.stringify({ error: "Cross-origin requests are not allowed" }));
        return;
      }
      proxyToClipper(request, response, backendPort, url.pathname, url.search);
      return;
    }

    if (url.pathname === "/dashboard" || url.pathname.startsWith("/dashboard/")) {
      if (!["GET", "HEAD", "POST"].includes(request.method)) {
        response.writeHead(405, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("Method not allowed");
        return;
      }
      if (request.method === "POST" && !sameOrigin(request)) {
        response.writeHead(403, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("Cross-origin requests are not allowed");
        return;
      }
      if (!(await agent.ensure())) {
        response.writeHead(503, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("AgentBhai did not start. Install it with: .venv-clipper\\Scripts\\python.exe -m pip install -e agentbhai, then retry.");
        return;
      }
      proxyToAgentBhai(request, response, agentPort);
      return;
    }

    if (url.pathname === "/hub" || url.pathname.startsWith("/hub/")) {
      if (url.pathname === "/hub") {
        response.writeHead(302, { Location: `/hub/${url.search}` });
        response.end();
        return;
      }
      if (!["GET", "HEAD", "POST", "PUT"].includes(request.method)) {
        response.writeHead(405, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("Method not allowed");
        return;
      }
      if (!["GET", "HEAD"].includes(request.method) && !sameOrigin(request)) {
        response.writeHead(403, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("Cross-origin requests are not allowed");
        return;
      }
      if (!(await hub.ensure())) {
        response.writeHead(503, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("AgentBhai Hub did not start. Install it with: .venv-clipper\\Scripts\\python.exe -m pip install -e \"agentbhai[hub]\", then retry.");
        return;
      }
      proxyToAgentBhai(request, response, hubPort, request.url.slice("/hub".length));
      return;
    }

    if (url.pathname === "/automation" || url.pathname.startsWith("/automation/")) {
      if (url.pathname === "/automation") {
        response.writeHead(302, { Location: `/automation/${url.search}` });
        response.end();
        return;
      }
      if (!["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"].includes(request.method)) {
        response.writeHead(405, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("Method not allowed");
        return;
      }
      if (!["GET", "HEAD"].includes(request.method) && !sameOrigin(request)) {
        response.writeHead(403, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("Cross-origin requests are not allowed");
        return;
      }
      if (!(await automation.ensure())) {
        response.writeHead(503, { "Content-Type": "text/plain; charset=utf-8" });
        response.end("The Automation Agent did not start. Check the CLIPIT console, or run: cd automation; node index.js");
        return;
      }
      proxyToAgentBhai(request, response, automationPort, request.url.slice("/automation".length));
      return;
    }

    const file = publicFiles.get(url.pathname);

    if (!file || request.method !== "GET") {
      response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Not found");
      return;
    }

    try {
      const body = await fs.readFile(path.join(__dirname, file[0]));
      response.writeHead(200, {
        "Content-Type": file[1],
        "X-Content-Type-Options": "nosniff"
      });
      response.end(body);
    } catch (error) {
      console.error(`Unable to serve ${file[0]}:`, error);
      response.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Unable to load the requested page.");
    }
  });

  server.on("close", () => {
    if (backendProcess && backendProcess.exitCode === null) backendProcess.kill();
    agent.stop();
    hub.stop();
    automation.stop();
  });
  return server;
}

if (require.main === module) {
  let port = Number(process.env.CLIPIT_PORT || process.env.PORT || 4173);
  const automationPort = Number(process.env.AUTOMATION_PORT || 3456);
  if (port === automationPort) {
    // PORT=3456 is the Automation Agent's old (Agenttube) port, often left in a merged .env.
    console.warn(`PORT=${port} is the Automation Agent's port; CLIPIT is using 4173 instead. Set CLIPIT_PORT to choose another.`);
    port = 4173;
  }
  const host = process.env.CLIPIT_HOST || "127.0.0.1";
  if (!["127.0.0.1", "localhost", "::1"].includes(host)) {
    const authEnabled = ["1", "true", "yes"].includes(String(process.env.CLIPIT_AUTH_ENABLED || "").toLowerCase());
    if (!authEnabled || process.env.CLIPIT_TRUST_PROXY !== "true" || process.env.CLIPIT_COOKIE_SECURE !== "true") {
      throw new Error("Non-loopback deployment requires authentication, a trusted TLS reverse proxy, and secure cookies.");
    }
  }
  createServer({ startBackend: true }).listen(port, host, () => {
    console.log(`CLIPIT is running at http://${host}:${port}`);
  });
}

module.exports = { createServer, lazyProcess };
