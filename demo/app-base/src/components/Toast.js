export function Toast() {
  return `<div data-component="Toast" class="toast" role="status" aria-live="polite"></div>`;
}

export function toast(root, message) {
  root.textContent = message;
  setTimeout(() => { root.textContent = ""; }, 8000);
}
