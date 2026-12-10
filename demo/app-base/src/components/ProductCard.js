import { Button } from "./Button.js";
import { Rating } from "./Rating.js";

export function ProductCard(p) {
  return `<article data-component="ProductCard" class="card">
    <img src="${p.img}" alt="${p.alt}" width="320" height="200">
    <h3><a href="product.html?id=${p.id}">${p.name}</a></h3>
    ${Rating(p.stars, p.reviews)}
    <p class="price">€${p.price}</p>
    ${Button({ label: "Add to cart", ariaLabel: `Add to cart: ${p.name}` })}
  </article>`;
}
