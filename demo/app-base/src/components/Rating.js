export function Rating(stars, count) {
  return `<p data-component="Rating" class="rating">
    <span aria-hidden="true">${"★".repeat(stars)}${"☆".repeat(5 - stars)}</span>
    <span class="visually-hidden">Rated ${stars} out of 5</span>
    (${count} reviews)
  </p>`;
}
