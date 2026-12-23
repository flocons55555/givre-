"use strict";
// Décor de glace et réfraction des panneaux.

const REDUCED_GLASS = matchMedia("(prefers-reduced-transparency: reduce)").matches;

function seeded(seed) {
  return () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
}

function paintScene() {
  const canvas = document.getElementById("scene");
  const w = (canvas.width = innerWidth);
  const h = (canvas.height = innerHeight);
  const c = canvas.getContext("2d");
  const random = seeded(77);

  const water = c.createLinearGradient(0, 0, w * 0.5, h);
  water.addColorStop(0, "#5fb9bd");
  water.addColorStop(0.45, "#1a7484");
  water.addColorStop(1, "#08323f");
  c.fillStyle = water;
  c.fillRect(0, 0, w, h);

  // Plaques de glace : des facettes translucides qui se chevauchent.
  for (let i = 0; i < 26; i++) {
    const x = random() * w, y = random() * h, r = 110 + random() * 270;
    const sides = 5 + Math.floor(random() * 3), turn = random() * 6;
    c.beginPath();
    for (let s = 0; s < sides; s++) {
      const a = turn + (s / sides) * Math.PI * 2, d = r * (0.6 + random() * 0.5);
      c.lineTo(x + Math.cos(a) * d, y + Math.sin(a) * d * 0.75);
    }
    c.closePath();
    c.fillStyle = random() > 0.45 ? `rgb(214 250 245 / ${0.05 + random() * 0.13})` : `rgb(4 40 54 / ${0.08 + random() * 0.16})`;
    c.fill();
    c.strokeStyle = `rgb(230 255 252 / ${0.15 + random() * 0.35})`;
    c.lineWidth = 0.8 + random() * 1.6;
    c.stroke();
  }

  // Lumière chaude rasante, seule couleur chaude du décor.
  const sun = c.createRadialGradient(w, h, 0, w, h, Math.max(w, h) * 0.5);
  sun.addColorStop(0, "rgb(255 146 96 / .6)");
  sun.addColorStop(1, "rgb(255 146 96 / 0)");
  c.fillStyle = sun;
  c.fillRect(0, 0, w, h);
}

// Carte de déplacement : neutre au centre, elle pousse les pixels près du bord,
// comme l'épaisseur courbe d'un bloc de verre.
function displacementMap(w, h, radius) {
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const context = canvas.getContext("2d");
  const image = context.createImageData(w, h);
  const band = Math.min(22, h / 2, w / 2);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const px = x + 0.5 - w / 2, py = y + 0.5 - h / 2;
      const qx = Math.abs(px) - (w / 2 - radius), qy = Math.abs(py) - (h / 2 - radius);
      const ox = Math.max(qx, 0), oy = Math.max(qy, 0), corner = Math.hypot(ox, oy);
      const depth = radius - corner - Math.min(Math.max(qx, qy), 0);
      let dx = 0, dy = 0;
      if (depth < band) {
        const force = (1 - Math.max(depth, 0) / band) ** 2;
        if (corner > 0) { dx = ox / corner; dy = oy / corner; } else if (qx > qy) dx = 1; else dy = 1;
        dx *= -Math.sign(px) * force;
        dy *= -Math.sign(py) * force;
      }
      const i = (y * w + x) * 4;
      image.data[i] = 128 + dx * 127;
      image.data[i + 1] = 128 + dy * 127;
      image.data[i + 2] = 128;
      image.data[i + 3] = 255;
    }
  }
  context.putImageData(image, 0, 0);
  return canvas.toDataURL();
}

function refract(element, index) {
  const w = Math.round(element.offsetWidth), h = Math.round(element.offsetHeight);
  if (!w || !h) return;
  const radius = Math.min(parseFloat(getComputedStyle(element).borderTopLeftRadius) || 0, w / 2, h / 2);
  const id = `refract-${index}`;
  document.getElementById(id)?.remove();
  const holder = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  holder.innerHTML = `<filter id="${id}" x="0" y="0" width="${w}" height="${h}" filterUnits="userSpaceOnUse" primitiveUnits="userSpaceOnUse" color-interpolation-filters="sRGB">
    <feImage href="${displacementMap(w, h, radius)}" x="0" y="0" width="${w}" height="${h}" result="map"/>
    <feDisplacementMap in="SourceGraphic" in2="map" scale="70" xChannelSelector="R" yChannelSelector="G"/>
  </filter>`;
  document.getElementById("filters").append(holder.firstElementChild);
  element.style.setProperty("--refract", `url(#${id})`);
}

paintScene();
let repaint;
addEventListener("resize", () => {
  clearTimeout(repaint);
  repaint = setTimeout(paintScene, 120);
});
if (!REDUCED_GLASS) {
  document.querySelectorAll("[data-liquid]").forEach((element, index) => {
    let timer;
    new ResizeObserver(() => {
      clearTimeout(timer);
      timer = setTimeout(() => refract(element, index), 120);
    }).observe(element);
  });
}
