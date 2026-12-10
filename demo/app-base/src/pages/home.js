import { Header } from "../components/Header.js";
import { Footer } from "../components/Footer.js";
import { Carousel, startCarousel } from "../components/Carousel.js";
import { ProductCard } from "../components/ProductCard.js";
import { PRODUCTS } from "./data.js";

document.getElementById("app").innerHTML = `
  ${Header("index.html")}
  <main id="main">
    <h1>Gear for the long way round</h1>
    ${Carousel(["Winter sale: 20% off sleeping bags", "Free repairs for life", "New: Ridgeline 2P Tent"])}
    <h2>Popular this week</h2>
    <div class="grid">${PRODUCTS.slice(0, 3).map(ProductCard).join("")}</div>
  </main>
  ${Footer()}`;
startCarousel(document.querySelector('[data-component="Carousel"]'));
