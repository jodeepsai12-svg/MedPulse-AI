/** Authentication UI controller: One-Click Demo Login, Sign In, Sign Up, Demo Hints. */

import { apiRequest, clearToken, getToken, setToken } from "./api.js";

function showAuthError(message) {
  const el = document.getElementById("auth-error");
  if (!message) {
    el.classList.add("hidden");
    el.textContent = "";
    return;
  }
  el.textContent = message;
  el.classList.remove("hidden");
}

export async function loadAuthMetadata() {
  try {
    const [facData, demoData] = await Promise.all([
      apiRequest("/api/auth/facilities"),
      apiRequest("/api/auth/demo-accounts"),
    ]);

    const facSelect = document.getElementById("signup-facility");
    facSelect.innerHTML = facData.facilities
      .map((f) => `<option value="${f.id}">${f.code} · ${f.name}</option>`)
      .join("");

    document.getElementById("demo-password-badge").textContent = `Password: ${demoData.demo_password}`;

    const listEl = document.getElementById("demo-accounts-list");
    listEl.innerHTML = demoData.accounts
      .map(
        (acc) => `
        <button type="button" class="demo-account-chip" data-demo-email="${acc.email}">
          <strong>${acc.full_name} ${acc.is_demo_user ? "★" : ""}</strong>
          <span>${acc.role} · ${acc.facility_name || ""}</span>
          <code>${acc.email}</code>
        </button>`
      )
      .join("");
  } catch (err) {
    showAuthError(err.message);
  }
}

export function initAuthHandlers(onAuthenticated) {
  const tabSignIn = document.getElementById("tab-signin");
  const tabSignUp = document.getElementById("tab-signup");
  const signInForm = document.getElementById("signin-form");
  const signUpForm = document.getElementById("signup-form");
  const demoBtn = document.getElementById("demo-login-btn");

  tabSignIn.addEventListener("click", () => {
    tabSignIn.classList.add("active");
    tabSignUp.classList.remove("active");
    signInForm.classList.remove("hidden");
    signUpForm.classList.add("hidden");
    showAuthError("");
  });

  tabSignUp.addEventListener("click", () => {
    tabSignUp.classList.add("active");
    tabSignIn.classList.remove("active");
    signUpForm.classList.remove("hidden");
    signInForm.classList.add("hidden");
    showAuthError("");
  });

  demoBtn.addEventListener("click", async () => {
    showAuthError("");
    demoBtn.disabled = true;
    try {
      const auth = await apiRequest("/api/auth/demo-login", { method: "POST", body: JSON.stringify({}) });
      setToken(auth.access_token);
      await onAuthenticated(auth.user);
    } catch (err) {
      showAuthError(err.message);
    } finally {
      demoBtn.disabled = false;
    }
  });

  document.getElementById("demo-accounts-list").addEventListener("click", async (e) => {
    const chip = e.target.closest("[data-demo-email]");
    if (!chip) return;
    const email = chip.dataset.demoEmail;
    showAuthError("");
    try {
      const auth = await apiRequest("/api/auth/demo-login", {
        method: "POST",
        body: JSON.stringify({ email }),
      });
      setToken(auth.access_token);
      await onAuthenticated(auth.user);
    } catch (err) {
      showAuthError(err.message);
    }
  });

  signInForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    showAuthError("");
    try {
      const auth = await apiRequest("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          email: document.getElementById("signin-email").value.trim(),
          password: document.getElementById("signin-password").value,
        }),
      });
      setToken(auth.access_token);
      await onAuthenticated(auth.user);
    } catch (err) {
      showAuthError(err.message);
    }
  });

  signUpForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    showAuthError("");
    try {
      const facVal = document.getElementById("signup-facility").value;
      const auth = await apiRequest("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          full_name: document.getElementById("signup-name").value.trim(),
          email: document.getElementById("signup-email").value.trim(),
          role: document.getElementById("signup-role").value,
          facility_id: facVal ? Number(facVal) : null,
          password: document.getElementById("signup-password").value,
        }),
      });
      setToken(auth.access_token);
      await onAuthenticated(auth.user);
    } catch (err) {
      showAuthError(err.message);
    }
  });
}

export async function restoreSession() {
  if (!getToken()) return null;
  try {
    return await apiRequest("/api/auth/me");
  } catch {
    clearToken();
    return null;
  }
}
