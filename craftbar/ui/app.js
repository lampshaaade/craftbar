// Bar UI. Python pushes state with bar.setState(); actions go through window.pywebview.api.
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const api = () => window.pywebview.api;

const st = { base: "idle", local: null, action: null, placeholder: "", index: 0, count: 0,
             progress: 0, label: "", message: "", error: false, variants: 3 };

function visibleMode() {
  if (["busy", "message", "result", "expand"].includes(st.base)) return st.base;
  return st.local || st.base;
}

function render() {
  const mode = visibleMode();
  const promptLike = ["prompt", "expand", "result"].includes(mode);
  for (const g of $$(".group")) g.classList.toggle("on", g.dataset.mode.split(" ").includes(mode));
  for (const el of $$("[data-only]")) el.hidden = el.dataset.only !== mode;
  $("#counter").textContent = `${st.index + 1}/${st.count}`;
  $("#busy-label").textContent = st.label || "Génération…";
  $("#progress-fill").style.width = `${Math.round(st.progress * 100)}%`;
  $("#message").textContent = st.message;
  $("#bar").classList.toggle("error", st.error);
  $(".update-dot").hidden = !st.update;
  $("#update-item").hidden = !st.update;
  if (st.update) $("#update-item").textContent = `Mise à jour vers v${st.update.version} disponible — installer`;
  const input = $("#prompt");
  if (promptLike) {
    input.placeholder = mode === "expand" ? "Ajoutez une consigne (facultatif)…"
                      : mode === "result" ? "Modifiez la consigne et relancez…" : st.placeholder;
  }
  $$("#variants button, #nvar button").forEach((b) => b.classList.toggle("sel", +b.dataset.n === st.variants));
  // the count only matters for actions that make variants (not a text selection)
  $("#nvar").hidden = !promptLike || (mode === "prompt" && st.action === "select_by_text");
  requestAnimationFrame(fit);
}

function fit() {
  const bar = $("#bar");
  const panel = [$("#menu"), $("#harmo")].find((p) => !p.hidden);
  const w = Math.max(bar.offsetWidth, panel ? 310 : 0);
  const h = panel ? 48 + panel.offsetHeight + 4 : bar.offsetHeight;
  api()?.resize(Math.ceil(w), Math.ceil(h));
}

let busySince = null;
setInterval(() => {
  if (busySince !== null) $("#elapsed").textContent = `${Math.floor((Date.now() - busySince) / 1000)} s`;
}, 500);

window.bar = {
  setState(s) {
    const prevBase = st.base;
    if (s.mode === "busy" && busySince === null) { busySince = Date.now(); $("#elapsed").textContent = "0 s"; }
    if (s.mode && s.mode !== "busy") busySince = null;
    Object.assign(st, s);
    if (s.mode) st.base = s.mode;
    // leaving a selection drops a pending fill / text-selection prompt
    if (prevBase === "selection" && st.base === "idle" && ["generative_fill", "select_by_text"].includes(st.action)) {
      st.local = null; st.action = null;
    }
    render();
  },
};

function openPrompt(action, placeholder) {
  st.local = "prompt"; st.action = action; st.placeholder = placeholder;
  $("#prompt").value = "";
  render();
  setTimeout(() => $("#prompt").focus(), 30);
}

function closePrompt() {
  st.local = null; st.action = null;
  if (st.base === "result") api().close_result();
  render();
}

function go() {
  const text = $("#prompt").value;
  const mode = visibleMode();
  if (mode === "expand") api().generative_expand(text);
  else if (mode === "result") api().regenerate(text);
  else if (st.action) api()[st.action](text);
  // the prompt has been sent: the bar now follows Python (busy, then result or the selection)
  st.local = null; st.action = null;
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) {
    if (!e.target.closest(".menu")) { $("#menu").hidden = true; $("#harmo").hidden = true; fit(); }
    return;
  }
  if (b.dataset.dir) {
    $$(".seg button").forEach((x) => x.classList.toggle("sel", x === b));
    return;
  }
  if (b.dataset.out) {
    $$(".seg2 button").forEach((x) => x.classList.toggle("sel", x === b));
    return;
  }
  if (b.id === "h-apply") {
    const dir = $(".seg button.sel").dataset.dir;
    api().harmonize({
      direction: dir, density: $("#h-density").checked, definition: $("#h-definition").checked,
      wb: $("#h-wb").checked, saturation: $("#h-saturation").checked,
      strength: +$("#h-strength").value / 100, ai: $("#h-ai").checked,
      output: $(".seg2 button.sel").dataset.out,
    });
    $("#harmo").hidden = true;
    return fit();
  }
  if (b.dataset.prompt) return openPrompt(b.dataset.prompt, b.dataset.placeholder);
  if (b.id === "go") return go();
  if (b.dataset.expand) { $("#menu").hidden = true; api().expand_preset(b.dataset.expand, $("#prompt").value); return fit(); }
  if (b.dataset.n) { st.variants = +b.dataset.n; api().set_variations(st.variants); return render(); }
  const act = b.dataset.act;
  if (!act) return;
  if (act === "menu") { $("#harmo").hidden = true; $("#menu").hidden = !$("#menu").hidden; return render(); }
  if (act === "harmo") { $("#menu").hidden = true; $("#harmo").hidden = !$("#harmo").hidden; return render(); }
  if (act === "update_now") { $("#menu").hidden = true; fit(); return api().update_now(); }
  if (act === "show_tutorial") { $("#menu").hidden = true; fit(); return api().show_tutorial(); }
  if (act === "close") return closePrompt();
  if (act === "prev") return api().variation(-1);
  if (act === "next") return api().variation(1);
  if (act === "hide") { $("#menu").hidden = true; return api().hide(); }
  if (act === "reset_position") { $("#pin").checked = false; $("#menu").hidden = true; fit(); return api().reset_position(); }
  api()[act]();
});

$("#prompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter") go();
  if (e.key === "Escape") closePrompt();
});
$(".grip").addEventListener("mousedown", () => api().dragged());
$("#h-strength").addEventListener("input", (e) => { $("#h-strength-v").textContent = `${e.target.value} %`; });
$("#pin").addEventListener("change", (e) => api().pin(e.target.checked));
$("#native").addEventListener("change", (e) => api().set_native(e.target.checked));
$("#hair").addEventListener("change", (e) => api().set_hair_refine(e.target.checked));
$("#cutmask").addEventListener("change", (e) => api().set_cutout_as_mask(e.target.checked));
window.addEventListener("focus", () => api()?.set_focused(true));
window.addEventListener("blur", () => api()?.set_focused(false));
window.addEventListener("pywebviewready", () => { api().ready().then((s) => bar.setState(s)); });
render();
