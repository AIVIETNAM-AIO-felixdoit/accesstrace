import { Button } from "./Button.js";

export function SearchBox() {
  return `<form data-component="SearchBox" role="search" action="products.html">
    <label for="q">Search gear</label>
    <input id="q" name="q" type="search" autocomplete="off">
    ${Button({ label: "Search", type: "submit" })}
  </form>`;
}
