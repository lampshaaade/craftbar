// CraftBar tutorial: six illustrated pages. The sketches are inline SVG (no external images).
const $ = (s) => document.querySelector(s);
const api = () => window.pywebview && window.pywebview.api;

// ---- sketch building blocks (viewBox 520 x 200) --------------------------------------------------
const BLUE = "#1473e6";
const svg = (inner) =>
  `<svg viewBox="0 0 520 200" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, sans-serif">` +
  `<defs><pattern id="chk" width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="8" fill="#555"/>` +
  `<rect width="4" height="4" fill="#6a6a6a"/><rect x="4" y="4" width="4" height="4" fill="#6a6a6a"/></pattern>` +
  `<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4b7bb0"/><stop offset="1" stop-color="#e7b98a"/></linearGradient>` +
  `<marker id="ar" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0 0L7 4L0 8z" fill="#6aa9ff"/></marker></defs>` +
  `<rect width="520" height="200" fill="#1f1f1f"/>${inner}</svg>`;

// a schematic PhotoCraft canvas: dark panel, picture with sky, hills and a person
const scene = ({ x = 70, y = 14, w = 380, h = 130, person = true, cutout = false } = {}) => {
  const px = x + w * 0.5, py = y + h;
  let s = `<rect x="14" y="8" width="492" height="146" rx="5" fill="#2b2b2b" stroke="#3d3d3d"/>` +
    `<rect x="20" y="14" width="40" height="134" rx="3" fill="#333"/>` +
    `<rect x="462" y="14" width="38" height="134" rx="3" fill="#333"/>` +
    `<circle cx="40" cy="30" r="6" fill="#555"/><circle cx="40" cy="52" r="6" fill="#555"/><circle cx="40" cy="74" r="6" fill="#555"/>`;
  if (cutout) {
    s += `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="url(#chk)"/>`;
  } else {
    s += `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="url(#sky)"/>` +
      `<circle cx="${x + w * 0.82}" cy="${y + h * 0.28}" r="14" fill="#fbe7b5"/>` +
      `<path d="M${x} ${y + h}V${y + h * 0.66}L${x + w * 0.2} ${y + h * 0.42}L${x + w * 0.38} ${y + h * 0.64}L${x + w * 0.58} ${y + h * 0.36}L${x + w * 0.8} ${y + h * 0.62}L${x + w} ${y + h * 0.5}V${y + h}z" fill="#3c5a45"/>`;
  }
  if (person) {
    s += `<circle cx="${px}" cy="${py - 74}" r="13" fill="#2a2320"/><path d="M${px - 24} ${py}c0-34 10-48 24-48s24 14 24 48z" fill="#2a2320"/>`;
  }
  return s;
};

// the bar: a pill of buttons. items: [text, state] where state is "", "hl" (outlined) or "pri" (blue)
const bar = (items, x, y) => {
  let cx = x + 22, out = "";
  const widths = items.map(([t]) => Math.max(18, t.length * 5.8 + 18));
  const total = widths.reduce((a, b) => a + b, 0) + 22 + 28;
  out += `<rect x="${x}" y="${y}" width="${total}" height="30" rx="6" fill="#2b2b2b" stroke="#555"/>` +
    `<text x="${x + 8}" y="${y + 19}" font-size="12" fill="#a8a8a8">⠿</text>`;
  items.forEach(([t, st], i) => {
    const w = widths[i];
    if (st === "pri") out += `<rect x="${cx}" y="${y + 5}" width="${w - 2}" height="20" rx="10" fill="${BLUE}"/>`;
    if (st === "hl") out += `<rect x="${cx}" y="${y + 4}" width="${w - 2}" height="22" rx="5" fill="none" stroke="#6aa9ff" stroke-width="1.6"/>`;
    out += `<text x="${cx + (w - 2) / 2}" y="${y + 19}" font-size="10" text-anchor="middle" fill="${st === "pri" ? "#fff" : "#e8e8e8"}">${t}</text>`;
    cx += w;
  });
  out += `<text x="${x + total - 14}" y="${y + 20}" font-size="13" fill="#e8e8e8">⋯</text>`;
  return { svg: out, width: total };
};

const barAt = (items, y = 160) => {
  const probe = bar(items, 0, y);
  return bar(items, Math.round((520 - probe.width) / 2), y).svg;
};

const note = (x, y, t, anchor = "start") =>
  `<text x="${x}" y="${y}" font-size="11" fill="#6aa9ff" text-anchor="${anchor}">${t}</text>`;

const ants = (d) => `<path d="${d}" fill="rgba(20,115,230,.12)" stroke="#fff" stroke-width="1.4" stroke-dasharray="4 3"/>`;

// ---- the six pages ------------------------------------------------------------------------------
const PAGES = [
  {
    title: "Bienvenue dans CraftBar",
    body: `<p>La barre <b>suit ce que vous faites dans PhotoCraft</b> et vous propose les actions utiles à chaque instant.</p>
           <p>Elle se place près de la sélection, et vous pouvez la déplacer par la poignée ⠿.</p>`,
    art: () => svg(scene() + barAt([["Sélectionner le sujet", ""], ["Supprimer l'arrière-plan", ""], ["Générer une image", ""]]) +
      note(260, 152, "↓ la barre propose les actions utiles", "middle")),
  },
  {
    title: "Sans sélection",
    body: `<p>Rien n'est sélectionné : la barre propose <b>Sélectionner le sujet</b>, <b>Supprimer l'arrière-plan</b> et
           <b>Générer une image</b>.</p>
           <p>Choisissez un calque, puis cliquez sur l'action voulue.</p>`,
    art: () => svg(scene() + barAt([["Sélectionner le sujet", "hl"], ["Supprimer l'arrière-plan", ""], ["Générer une image", ""]])),
  },
  {
    title: "Avec une sélection",
    body: `<p><b>Remplissage génératif</b> : ajoutez une consigne, ou laissez vide pour <b>effacer et reconstruire le fond</b>.</p>
           <p><b>Supprimer l'objet</b> : entourez-le d'une sélection grossière, la barre s'occupe du reste.</p>`,
    art: () => svg(scene() + ants("M214 56c10-16 62-16 72 0c10 24 12 60 8 84h-88c-4-24-2-60 8-84z") +
      barAt([["Remplissage génératif", "pri"], ["Supprimer l'objet", "hl"], ["Inverser", ""], ["Désélectionner", ""]]) +
      note(318, 92, "sélection grossière")),
  },
  {
    title: "Étendre la toile",
    body: `<p>Prenez l'outil <b>Recadrage</b> et tirez le cadre <b>au-delà de l'image</b> : la barre propose
           <span class="tag">Extension générative</span>.</p>
           <p>Ou utilisez les formats rapides du menu <b>⋯</b> (+25 %, 1:1, 4:5, 16:9…).</p>`,
    art: () => svg(scene({ x: 130, y: 30, w: 260, h: 100 }) +
      `<rect x="88" y="16" width="344" height="128" fill="none" stroke="${BLUE}" stroke-width="1.6" stroke-dasharray="6 3"/>` +
      [[88, 16], [260, 16], [432, 16], [88, 80], [432, 80], [88, 144], [260, 144], [432, 144]]
        .map(([a, b]) => `<rect x="${a - 3}" y="${b - 3}" width="6" height="6" fill="#fff" stroke="${BLUE}"/>`).join("") +
      note(94, 28, "cadre du recadrage") +
      barAt([["✦ Extension générative", "pri"], ["consigne…", ""], ["Générer", "pri"]])),
  },
  {
    title: "Arrière-plan et couleurs",
    body: `<p>Sélectionnez le <b>calque détouré</b> puis cliquez sur <b>Générer un arrière-plan</b> : décrivez le décor.</p>
           <p><b>Harmoniser</b> accorde ensuite les couleurs du sujet et du fond.</p>`,
    art: () => svg(scene({ cutout: true }) + barAt([["Générer un arrière-plan", "hl"], ["Harmoniser", "hl"], ["Générer une image", ""]]) +
      note(76, 30, "calque détouré (fond transparent)")),
  },
  {
    title: "Les variantes",
    body: `<p>Chaque génération donne <b>×1</b> ou <b>×3</b> variantes : <b>‹ ›</b> pour les comparer, <b>✕</b> pour fermer.
           Resélectionnez le calque pour les retrouver.</p>
           <p>Le menu <b>⋯</b> regroupe les options, et « Revoir le tutoriel ».</p>`,
    art: () => svg(scene() + barAt([["‹ 2/3 ›", ""], ["Plus ensoleillé…", ""], ["×1  ×3", "hl"], ["Générer", "pri"], ["✕", ""]]) +
      note(260, 152, "↓ comparer, ajuster, fermer", "middle")),
  },
];

// ---- navigation ---------------------------------------------------------------------------------
let page = 0;
let closing = false;

function render() {
  const p = PAGES[page];
  $("#art").innerHTML = p.art();
  $("#title").textContent = p.title;
  $("#body").innerHTML = p.body;
  $("#prev").hidden = page === 0;
  $("#next").textContent = page === PAGES.length - 1 ? "C'est parti" : "Suivant ›";
  $("#dots").innerHTML = PAGES.map((_, i) => `<i class="${i === page ? "on" : ""}"></i>`).join("");
}

function go(delta) {
  if (page + delta >= PAGES.length) return finish();
  page = Math.max(0, page + delta);
  render();
}

function finish() {
  if (closing) return;
  closing = true;                       // end or "Passer": counts as seen
  const a = api();
  if (a) a.tutorial_done();
}

$("#prev").addEventListener("click", () => go(-1));
$("#next").addEventListener("click", () => go(1));
$("#skip").addEventListener("click", finish);
window.addEventListener("keydown", (e) => {
  if (e.key === "ArrowRight") go(1);
  else if (e.key === "ArrowLeft") go(-1);
  else if (e.key === "Escape") finish();
});
const start = parseInt(location.hash.slice(1), 10);   // #3 opens page 3 (used by screenshots)
if (start >= 1 && start <= PAGES.length) page = start - 1;
render();
