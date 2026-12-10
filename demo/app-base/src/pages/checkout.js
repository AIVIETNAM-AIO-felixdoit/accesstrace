import { Header } from "../components/Header.js";
import { Footer } from "../components/Footer.js";
import { Button } from "../components/Button.js";
import { FormField, validate } from "../components/FormField.js";
import { Modal, wireModal } from "../components/Modal.js";

document.getElementById("app").innerHTML = `
  ${Header("cart.html")}
  <main id="main">
    <h1>Checkout</h1>
    <form id="checkout" novalidate>
      ${FormField({ id: "name", label: "Full name", autocomplete: "name", required: true })}
      ${FormField({ id: "email", label: "Email", type: "email", autocomplete: "email", required: true })}
      ${FormField({ id: "address", label: "Street address", autocomplete: "street-address", required: true })}
      ${FormField({ id: "postcode", label: "Postcode", autocomplete: "postal-code", required: true, hint: "For example 1012 AB" })}
      ${Button({ label: "Review order", variant: "ghost", id: "review" })}
      ${Button({ label: "Place order", type: "submit" })}
    </form>
    ${Modal({ id: "summary", title: "Order summary", body: "<p>Ridgeline 2P Tent, Lumen Headlamp. Total €324. You can change this until you place the order.</p>" })}
  </main>
  ${Footer()}`;
const form = document.getElementById("checkout");
form.addEventListener("submit", (e) => { e.preventDefault(); validate(form); });
wireModal(document.getElementById("summary"), document.getElementById("review"));
