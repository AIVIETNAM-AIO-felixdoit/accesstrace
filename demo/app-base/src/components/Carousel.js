import { css } from "./css.js";
import { Button } from "./Button.js";
css("src/components/Carousel.css");

export function Carousel(slides) {
  const items = slides.map((s, i) =>
    `<div class="carousel__slide" role="group" aria-roledescription="slide"
       aria-label="${i + 1} of ${slides.length}"${i ? " hidden" : ""}><h2>${s}</h2></div>`).join("");
  return `<section data-component="Carousel" class="carousel" aria-roledescription="carousel" aria-label="Featured">
    ${items}
    <div class="carousel__controls">
      ${Button({ label: "Pause", variant: "ghost", id: "carousel-toggle" })}
      ${Button({ label: "Next slide", variant: "ghost", id: "carousel-next" })}
    </div>
  </section>`;
}

export function startCarousel(root) {
  const slides = [...root.querySelectorAll(".carousel__slide")];
  let i = 0, playing = true;
  const show = (n) => { slides[i].hidden = true; i = (n + slides.length) % slides.length; slides[i].hidden = false; };
  const timer = setInterval(() => playing && show(i + 1), 3000);
  root.querySelector("#carousel-next").addEventListener("click", () => show(i + 1));
  const toggle = root.querySelector("#carousel-toggle");
  toggle.addEventListener("click", () => {
    playing = !playing;
    toggle.textContent = playing ? "Pause" : "Play";
  });
  return () => clearInterval(timer);
}
