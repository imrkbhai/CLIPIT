const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createServer } = require("./server");

test("shared workspace auth protects the app and administers accounts", async (t) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "clipit-auth-"));
  const keys = ["CLIPIT_AUTH_ENABLED", "CLIPIT_ADMIN_USERNAME", "CLIPIT_ADMIN_PASSWORD"];
  const previous = Object.fromEntries(keys.map((key) => [key, process.env[key]]));
  process.env.CLIPIT_AUTH_ENABLED = "true";
  process.env.CLIPIT_ADMIN_USERNAME = "workspace-admin";
  process.env.CLIPIT_ADMIN_PASSWORD = "correct-horse-battery-staple";

  const server = createServer({ authOptions: { accountsFile: path.join(directory, "accounts.json") } });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(async () => {
    await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    fs.rmSync(directory, { recursive: true, force: true });
  });

  const baseUrl = `http://127.0.0.1:${server.address().port}`;
  const [redirect, denied] = await Promise.all([
    fetch(baseUrl, { redirect: "manual" }),
    fetch(`${baseUrl}/api/clipper/jobs`)
  ]);
  assert.equal(redirect.status, 302);
  assert.equal(redirect.headers.get("location"), "/login.html");
  assert.equal(denied.status, 401);

  const login = await fetch(`${baseUrl}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Origin: baseUrl },
    body: JSON.stringify({ username: "workspace-admin", password: "correct-horse-battery-staple" })
  });
  assert.equal(login.status, 200);
  assert.match(login.headers.get("set-cookie"), /HttpOnly/);
  assert.match(login.headers.get("set-cookie"), /SameSite=Strict/);
  const cookie = login.headers.get("set-cookie").split(";")[0];

  const create = await fetch(`${baseUrl}/api/auth/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Origin: baseUrl, Cookie: cookie },
    body: JSON.stringify({ username: "editor.one", password: "another-strong-password", role: "user" })
  });
  assert.equal(create.status, 201);
  const created = await create.json();
  assert.equal(created.role, "user");
  assert.equal(Object.hasOwn(created, "hash"), false);

  const users = await fetch(`${baseUrl}/api/auth/users`, { headers: { Cookie: cookie } });
  assert.equal(users.status, 200);
  const userList = await users.json();
  assert.equal(userList.length, 2);

  const lastAdminDelete = await fetch(`${baseUrl}/api/auth/users/${userList[0].id}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Origin: baseUrl, Cookie: cookie },
    body: "{}"
  });
  assert.equal(lastAdminDelete.status, 400);

  const outsiderWrite = await fetch(`${baseUrl}/api/auth/users`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Origin: "http://example.invalid", Cookie: cookie },
    body: JSON.stringify({ username: "outsider", password: "another-strong-password", role: "admin" })
  });
  assert.equal(outsiderWrite.status, 403);
});
