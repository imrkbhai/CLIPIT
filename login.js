const form = document.querySelector("#login-form");
const errorMessage = document.querySelector("#login-error");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = form.querySelector('button[type="submit"]');
  submit.disabled = true;
  errorMessage.hidden = true;
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: form.elements.username.value,
        password: form.elements.password.value
      })
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || `Sign in failed (${response.status}).`);
    window.location.assign("/");
  } catch (error) {
    errorMessage.textContent = error.message || "Unable to sign in.";
    errorMessage.hidden = false;
  } finally {
    submit.disabled = false;
  }
});
