import { css } from "./css.js";
css("src/components/FormField.css");

export function FormField({ id, label, type = "text", autocomplete = "", required = false, hint = "" }) {
  const req = required ? " required aria-required=\"true\"" : "";
  const ac = autocomplete ? ` autocomplete="${autocomplete}"` : "";
  const hintHtml = hint ? `<span id="${id}-hint">${hint}</span>` : "";
  const described = hint ? `${id}-hint ${id}-error` : `${id}-error`;
  return `<div data-component="FormField" class="field">
    <label for="${id}">${label}${required ? " (required)" : ""}</label>
    ${hintHtml}
    <input id="${id}" name="${id}" type="${type}"${ac}${req} aria-describedby="${described}">
    <span class="field__error" id="${id}-error" role="alert"></span>
  </div>`;
}

export function validate(form) {
  let ok = true;
  form.querySelectorAll("input[required]").forEach((input) => {
    const err = form.querySelector(`#${input.id}-error`);
    const bad = !input.value.trim();
    input.setAttribute("aria-invalid", String(bad));
    err.textContent = bad ? `Please enter your ${input.labels[0].textContent.replace(" (required)", "").toLowerCase()}.` : "";
    if (bad && ok) { input.focus(); ok = false; }
  });
  return ok;
}
