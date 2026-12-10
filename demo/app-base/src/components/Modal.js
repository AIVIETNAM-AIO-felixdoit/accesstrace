import { css } from "./css.js";
import { Button } from "./Button.js";
css("src/components/Modal.css");

export function Modal({ id, title, body }) {
  return `<div data-component="Modal" class="modal-backdrop" id="${id}" hidden>
    <div class="modal" role="dialog" aria-modal="true" aria-labelledby="${id}-title">
      <h2 id="${id}-title">${title}</h2>
      <div>${body}</div>
      ${Button({ label: "Close", variant: "ghost", id: `${id}-close` })}
    </div>
  </div>`;
}

export function wireModal(root, opener) {
  const close = root.querySelector(`#${root.id}-close`);
  const focusables = () => [...root.querySelectorAll("button, a[href], input, select, textarea")];
  const hide = () => { root.hidden = true; opener.focus(); };
  opener.addEventListener("click", () => { root.hidden = false; close.focus(); });
  close.addEventListener("click", hide);
  root.addEventListener("keydown", (e) => {
    if (e.key === "Escape") hide();
    if (e.key !== "Tab") return;
    const f = focusables(), first = f[0], last = f[f.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
}
