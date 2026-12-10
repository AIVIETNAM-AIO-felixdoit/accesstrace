const LINKS = [
  ["index.html", "Home"],
  ["products.html", "All gear"],
  ["cart.html", "Cart"],
  ["account.html", "Account"],
];

export function NavMenu(current) {
  const items = LINKS.map(([href, label]) => {
    const here = href === current ? ' aria-current="page"' : "";
    return `<li><a href="${href}"${here}>${label}</a></li>`;
  }).join("");
  return `<nav data-component="NavMenu" aria-label="Main"><ul class="nav">${items}</ul></nav>`;
}
