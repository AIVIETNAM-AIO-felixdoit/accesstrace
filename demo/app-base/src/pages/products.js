import { Header } from "../components/Header.js";
import { Footer } from "../components/Footer.js";
import { ProductCard } from "../components/ProductCard.js";
import { PRODUCTS } from "./data.js";

document.getElementById("app").innerHTML = `
  ${Header("products.html")}
  <main id="main">
    <h1>All gear</h1>
    <div class="grid">${PRODUCTS.map(ProductCard).join("")}</div>
  </main>
  ${Footer()}`;
