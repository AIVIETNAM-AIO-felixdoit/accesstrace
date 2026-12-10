import { Header } from "../components/Header.js";
import { Footer } from "../components/Footer.js";
import { Button } from "../components/Button.js";
import { Modal, wireModal } from "../components/Modal.js";
import { PRODUCTS } from "./data.js";

const items = [PRODUCTS[0], PRODUCTS[3]];
document.getElementById("app").innerHTML = `
  ${Header("cart.html")}
  <main id="main">
    <h1>Your cart</h1>
    <table>
      <caption class="visually-hidden">Items in your cart</caption>
      <thead><tr><th scope="col">Item</th><th scope="col">Price</th></tr></thead>
      <tbody>${items.map((p) => `<tr><td>${p.name}</td><td>€${p.price}</td></tr>`).join("")}</tbody>
    </table>
    ${Button({ label: "Shipping options", variant: "ghost", id: "ship" })}
    <p><a href="checkout.html">Go to checkout</a></p>
    ${Modal({ id: "shipping", title: "Shipping options", body: "<p>Standard (3–5 days): free. Express (1–2 days): €9.</p>" })}
  </main>
  ${Footer()}`;
wireModal(document.getElementById("shipping"), document.getElementById("ship"));
