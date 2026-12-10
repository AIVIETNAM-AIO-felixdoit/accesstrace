import { SkipLink } from "./SkipLink.js";
import { NavMenu } from "./NavMenu.js";
import { SearchBox } from "./SearchBox.js";

export function Header(current) {
  return `<header data-component="Header" class="site-header">
    ${SkipLink()}
    <a class="logo" href="index.html">Fernway Outfitters</a>
    ${NavMenu(current)}
    ${SearchBox()}
  </header>`;
}
