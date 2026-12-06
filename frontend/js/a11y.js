/** Accessibility, escaping, debouncing, focus trapping, and toast helpers. */

let lastFocusedElement = null;

/**
 * Escape untrusted values before interpolating into HTML templates.
 * @param {*} value
 * @returns {string}
 */
export function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (m) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[m]);
}

/**
 * Debounce high-frequency input handlers.
 * @param {Function} fn
 * @param {number} delayMs
 * @returns {Function}
 */
export function debounce(fn, delayMs = 150) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delayMs);
  };
}

/**
 * Safely replace container children using a DocumentFragment batch.
 * @param {HTMLElement} container
 * @param {string} html
 */
export function renderHtmlFragment(container, html) {
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  const frag = document.createDocumentFragment();
  frag.appendChild(tpl.content);
  container.replaceChildren(frag);
}

/**
 * Display an accessible live-region toast notification.
 * @param {string} message
 * @param {boolean} isError
 */
export function showToast(message, isError = false) {
  const container = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${isError ? "error" : ""}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

/**
 * Open the accessible modal dialog and focus the first interactive control.
 * @param {string} title
 * @param {string} bodyHtml
 */
export function openModal(title, bodyHtml) {
  lastFocusedElement = document.activeElement;
  document.getElementById("modal-title").textContent = title;
  renderHtmlFragment(document.getElementById("modal-body"), bodyHtml);
  const overlay = document.getElementById("modal-overlay");
  overlay.classList.remove("hidden");
  const firstInput = overlay.querySelector("input, select, textarea, button");
  if (firstInput) firstInput.focus();
}

/**
 * Close the modal dialog and restore focus to the triggering element.
 */
export function closeModal() {
  document.getElementById("modal-overlay").classList.add("hidden");
  if (lastFocusedElement && typeof lastFocusedElement.focus === "function") {
    lastFocusedElement.focus();
  }
}

/**
 * Trap Tab/Shift+Tab inside open modals, close on Escape, and activate card buttons on Enter/Space.
 */
export function initA11yKeyboardHandlers() {
  document.addEventListener("keydown", (e) => {
    const overlay = document.getElementById("modal-overlay");
    if (!overlay.classList.contains("hidden")) {
      if (e.key === "Escape") {
        closeModal();
        return;
      }
      if (e.key === "Tab") {
        const focusables = Array.from(
          overlay.querySelectorAll("button, input, select, textarea, [href], [tabindex]:not([tabindex='-1'])")
        ).filter((el) => !el.disabled && el.offsetParent !== null);
        if (!focusables.length) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
      return;
    }
    if ((e.key === "Enter" || e.key === " ") && e.target.closest("[data-facility-card]")) {
      e.preventDefault();
      e.target.closest("[data-facility-card]").click();
    }
  });
}
