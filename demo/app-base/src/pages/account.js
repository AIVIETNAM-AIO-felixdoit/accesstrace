import { Header } from "../components/Header.js";
import { Footer } from "../components/Footer.js";
import { Button } from "../components/Button.js";
import { FormField, validate } from "../components/FormField.js";

document.getElementById("app").innerHTML = `
  ${Header("account.html")}
  <main id="main">
    <h1>Sign in</h1>
    <form id="signin" novalidate>
      ${FormField({ id: "email", label: "Email", type: "email", autocomplete: "username", required: true })}
      ${FormField({ id: "password", label: "Password", type: "password", autocomplete: "current-password", required: true, hint: "You can paste your password from a password manager." })}
      ${Button({ label: "Sign in", type: "submit" })}
    </form>
    <h2 id="help">Help</h2>
    <p>Call us on <a href="tel:+31200000000">020 000 0000</a> or email <a href="mailto:help@example.com">help@example.com</a>.</p>
  </main>
  ${Footer()}`;
const form = document.getElementById("signin");
form.addEventListener("submit", (e) => { e.preventDefault(); validate(form); });
