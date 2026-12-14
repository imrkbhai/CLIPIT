const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const SESSION_COOKIE = "clipit_session";
const SESSION_MS = 12 * 60 * 60 * 1000;
const USERNAME = /^[a-zA-Z0-9._-]{3,40}$/;

function createAuth(options = {}) {
  const enabled = ["1", "true", "yes"].includes(String(process.env.CLIPIT_AUTH_ENABLED || "").toLowerCase());
  const dataDir = process.env.CLIPPER_DATA_DIR || path.join(__dirname, "data", "clips");
  const accountsFile = options.accountsFile || path.join(dataDir, "accounts.json");
  const sessions = new Map();
  const loginAttempts = new Map();
  let accounts = [];

  function persist() {
    fs.mkdirSync(path.dirname(accountsFile), { recursive: true });
    const temporary = `${accountsFile}.${process.pid}.tmp`;
    fs.writeFileSync(temporary, JSON.stringify(accounts, null, 2), { mode: 0o600 });
    fs.renameSync(temporary, accountsFile);
  }

  function passwordRecord(password) {
    const salt = crypto.randomBytes(16);
    const hash = crypto.scryptSync(password, salt, 64);
    return { salt: salt.toString("hex"), hash: hash.toString("hex") };
  }

  function bootstrap() {
    if (fs.existsSync(accountsFile)) {
      try {
        const saved = JSON.parse(fs.readFileSync(accountsFile, "utf8"));
        if (!Array.isArray(saved) || saved.some((account) =>
          !account || typeof account.id !== "string" || !/^[a-f0-9-]{36}$/.test(account.id)
          || typeof account.username !== "string" || !USERNAME.test(account.username)
          || !["admin", "user"].includes(account.role)
          || !/^[a-f0-9]{32}$/.test(account.salt || "")
          || !/^[a-f0-9]{128}$/.test(account.hash || "")
          || typeof account.created_at !== "string")) {
          throw new Error("account file has an invalid shape");
        }
        accounts = saved;
        return;
      } catch (error) {
        throw new Error(`Could not load CLIPIT account store: ${error.message}`);
      }
    }
    const username = process.env.CLIPIT_ADMIN_USERNAME || "admin";
    const password = process.env.CLIPIT_ADMIN_PASSWORD || "";
    if (!USERNAME.test(username) || password.length < 12) {
      throw new Error("First shared-server startup requires CLIPIT_ADMIN_USERNAME and a CLIPIT_ADMIN_PASSWORD of at least 12 characters.");
    }
    accounts = [{ id: crypto.randomUUID(), username, role: "admin", ...passwordRecord(password), created_at: new Date().toISOString() }];
    persist();
  }

  if (enabled) bootstrap();

  function cookieFlags(request, maxAge) {
    const secure = process.env.CLIPIT_COOKIE_SECURE === "true" ? "; Secure" : "";
    return `Path=/; HttpOnly; SameSite=Strict; Max-Age=${maxAge}${secure}`;
  }

  function getSession(request) {
    if (!enabled) return null;
    const cookie = String(request.headers.cookie || "").split(";")
      .map((item) => item.trim()).find((item) => item.startsWith(`${SESSION_COOKIE}=`));
    if (!cookie) return null;
    let token;
    try { token = decodeURIComponent(cookie.slice(SESSION_COOKIE.length + 1)); } catch { return null; }
    const session = sessions.get(token);
    if (!session || session.expiresAt <= Date.now()) {
      sessions.delete(token);
      return null;
    }
    const account = accounts.find((item) => item.id === session.user.id);
    if (!account) {
      sessions.delete(token);
      return null;
    }
    return { id: account.id, username: account.username, role: account.role };
  }

  function sendJson(response, status, data, headers = {}) {
    const payload = JSON.stringify(data);
    response.writeHead(status, {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "Content-Length": Buffer.byteLength(payload),
      ...headers
    });
    response.end(payload);
  }

  function originMatches(request) {
    const origin = request.headers.origin;
    if (!origin) return false;
    try {
      const parsed = new URL(origin);
      if (parsed.host !== request.headers.host) return false;
      const local = ["127.0.0.1", "localhost", "::1"].includes(parsed.hostname);
      const trustedProxy = process.env.CLIPIT_TRUST_PROXY === "true";
      const forwardedProtocol = trustedProxy ? String(request.headers["x-forwarded-proto"] || "").split(",")[0] : "";
      const secureRequest = Boolean(request.socket.encrypted) || forwardedProtocol === "https";
      return local
        ? parsed.protocol === "http:" || (parsed.protocol === "https:" && secureRequest)
        : parsed.protocol === "https:" && secureRequest;
    } catch {
      return false;
    }
  }

  function readBody(request) {
    return new Promise((resolve, reject) => {
      let body = "";
      let size = 0;
      request.on("data", (chunk) => {
        size += chunk.length;
        if (size > 16_384) {
          reject(new Error("Request too large"));
          request.destroy();
          return;
        }
        body += chunk;
      });
      request.on("end", () => {
        try {
          const parsed = JSON.parse(body || "{}");
          if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Expected a JSON object");
          resolve(parsed);
        } catch (error) {
          reject(error);
        }
      });
      request.on("error", reject);
    });
  }

  function safeUser(account) {
    return { id: account.id, username: account.username, role: account.role, created_at: account.created_at };
  }

  function verify(password, account) {
    const actual = crypto.scryptSync(password, Buffer.from(account.salt, "hex"), 64);
    const expected = Buffer.from(account.hash, "hex");
    return actual.length === expected.length && crypto.timingSafeEqual(actual, expected);
  }

  function rateLimited(address) {
    const now = Date.now();
    const current = loginAttempts.get(address);
    if (!current || now - current.started > 15 * 60 * 1000) {
      loginAttempts.set(address, { started: now, count: 1 });
      return false;
    }
    current.count += 1;
    return current.count > 5;
  }

  function clientAddress(request) {
    if (process.env.CLIPIT_TRUST_PROXY === "true") {
      const forwarded = String(request.headers["x-forwarded-for"] || "").split(",")[0].trim();
      if (forwarded) return forwarded;
    }
    return request.socket.remoteAddress || "unknown";
  }

  async function handleApi(request, response, pathname) {
    if (pathname === "/api/auth/status" && request.method === "GET") {
      const user = getSession(request);
      return sendJson(response, 200, { enabled, authenticated: Boolean(user), user });
    }
    if (!enabled) return sendJson(response, 404, { error: "Authentication is disabled" });
    if (request.method !== "POST" && !(pathname === "/api/auth/users" && request.method === "GET")) {
      return sendJson(response, 405, { error: "Method not allowed" });
    }
    if (request.method !== "GET" && !originMatches(request)) {
      return sendJson(response, 403, { error: "Cross-origin requests are not allowed" });
    }
    if (pathname === "/api/auth/login" && request.method === "POST") {
      const address = clientAddress(request);
      if (rateLimited(address)) {
        return sendJson(response, 429, { error: "Too many sign-in attempts. Try again in 15 minutes." });
      }
      let body;
      try { body = await readBody(request); } catch (error) {
        return sendJson(response, 400, { error: error.message });
      }
      const account = accounts.find((item) => item.username.toLowerCase() === String(body.username || "").toLowerCase());
      if (!account || typeof body.password !== "string" || !verify(body.password, account)) {
        return sendJson(response, 401, { error: "Username or password is incorrect." });
      }
      loginAttempts.delete(address);
      const token = crypto.randomBytes(32).toString("base64url");
      const user = safeUser(account);
      sessions.set(token, { user, expiresAt: Date.now() + SESSION_MS });
      return sendJson(response, 200, { authenticated: true, user }, {
        "Set-Cookie": `${SESSION_COOKIE}=${encodeURIComponent(token)}; ${cookieFlags(request, SESSION_MS / 1000)}`
      });
    }
    if (pathname === "/api/auth/logout" && request.method === "POST") {
      const user = getSession(request);
      const cookie = String(request.headers.cookie || "").split(";")
        .map((item) => item.trim()).find((item) => item.startsWith(`${SESSION_COOKIE}=`));
      if (cookie) sessions.delete(decodeURIComponent(cookie.slice(SESSION_COOKIE.length + 1)));
      return sendJson(response, 200, { ok: true }, {
        "Set-Cookie": `${SESSION_COOKIE}=; ${cookieFlags(request, 0)}`
      });
    }
    const user = getSession(request);
    if (!user) return sendJson(response, 401, { error: "Sign in to continue." });
    if (pathname === "/api/auth/users" && request.method === "GET") {
      if (user.role !== "admin") return sendJson(response, 403, { error: "Administrator access is required." });
      return sendJson(response, 200, accounts.map(safeUser));
    }
    if (pathname === "/api/auth/users" && request.method === "POST") {
      if (user.role !== "admin") return sendJson(response, 403, { error: "Administrator access is required." });
      let body;
      try { body = await readBody(request); } catch (error) {
        return sendJson(response, 400, { error: error.message });
      }
      const username = String(body.username || "").trim();
      const password = String(body.password || "");
      const role = body.role === "admin" ? "admin" : "user";
      if (!USERNAME.test(username) || password.length < 12) {
        return sendJson(response, 400, { error: "Use a 3–40 character username and a password of at least 12 characters." });
      }
      if (accounts.some((item) => item.username.toLowerCase() === username.toLowerCase())) {
        return sendJson(response, 409, { error: "That username already exists." });
      }
      const account = { id: crypto.randomUUID(), username, role, ...passwordRecord(password), created_at: new Date().toISOString() };
      accounts.push(account);
      persist();
      return sendJson(response, 201, safeUser(account));
    }
    if (pathname === "/api/auth/users" && request.method === "POST") {
      return sendJson(response, 405, { error: "Method not allowed" });
    }
    const deleteMatch = pathname.match(/^\/api\/auth\/users\/([a-f0-9-]{36})$/);
    if (deleteMatch && request.method === "POST") {
      if (user.role !== "admin") return sendJson(response, 403, { error: "Administrator access is required." });
      let body;
      try { body = await readBody(request); } catch (error) {
        return sendJson(response, 400, { error: error.message });
      }
      const target = accounts.find((item) => item.id === deleteMatch[1]);
      if (!target) return sendJson(response, 404, { error: "Account not found." });
      if (target.role === "admin" && accounts.filter((item) => item.role === "admin").length <= 1) {
        return sendJson(response, 400, { error: "The last administrator account cannot be removed." });
      }
      accounts = accounts.filter((item) => item.id !== target.id);
      persist();
      return sendJson(response, 200, { ok: true });
    }
    return sendJson(response, 404, { error: "Not found" });
  }

  return {
    enabled,
    getSession,
    handleApi,
    isAdmin(request) {
      return getSession(request)?.role === "admin";
    }
  };
}

module.exports = { createAuth };
