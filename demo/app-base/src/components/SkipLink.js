export function SkipLink() {
  return `<a data-component="SkipLink" class="visually-hidden" href="#main"
    onfocus="this.classList.remove('visually-hidden')"
    onblur="this.classList.add('visually-hidden')">Skip to main content</a>`;
}
