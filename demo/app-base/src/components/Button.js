import { css } from "./css.js";
css("src/components/Button.css");

export function Button({ label, variant = "primary", type = "button", id = "", ariaLabel = "" }) {
  const cls = variant === "ghost" ? "btn btn--ghost" : "btn";
  const aria = ariaLabel ? ` aria-label="${ariaLabel}"` : "";
  const idAttr = id ? ` id="${id}"` : "";
  return `<button data-component="Button" class="${cls}" type="${type}"${idAttr}${aria}>${label}</button>`;
}
