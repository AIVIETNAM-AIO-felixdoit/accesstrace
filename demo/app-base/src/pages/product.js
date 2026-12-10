import { Header } from "../components/Header.js";
import { Footer } from "../components/Footer.js";
import { Button } from "../components/Button.js";
import { Rating } from "../components/Rating.js";
import { Toast, toast } from "../components/Toast.js";
import { PRODUCTS } from "./data.js";

const p = PRODUCTS[0];
document.getElementById("app").innerHTML = `
  ${Header("products.html")}
  <main id="main">
    <h1>${p.name}</h1>
    <img src="${p.img}" alt="${p.alt}" width="480" height="300">
    ${Rating(p.stars, p.reviews)}
    <p class="price">€${p.price}</p>
    <p>Freestanding, 1.9 kg, two doors and two vestibules. Pitches in under five minutes.</p>
    ${Button({ label: "Add to cart", id: "add" })}
    ${Toast()}
  </main>
  ${Footer()}`;
document.getElementById("add").addEventListener("click", () =>
  toast(document.querySelector('[data-component="Toast"]'), `${p.name} added to your cart.`));
