/* TibiaMaps Archive — client-side browser.
   No framework: the dataset is a single index.json, everything else is
   filtering, sorting and a pan/zoom preview modal. */
(function () {
  "use strict";

  var REPO = "https://github.com/MarketingPip/TibiaMaps";
  var RAW = "https://raw.githubusercontent.com/MarketingPip/TibiaMaps/main/";

  var entries = [];
  var state = { q: "", version: "", sort: "newest" };

  var grid = document.getElementById("grid");
  var countEl = document.getElementById("count");
  var emptyEl = document.getElementById("empty");
  var searchEl = document.getElementById("search");
  var versionEl = document.getElementById("version");
  var sortEl = document.getElementById("sort");

  /* ---------- helpers ---------- */
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function fmtBytes(n) {
    if (n == null) return "";
    var u = ["B", "KB", "MB", "GB"];
    var i = 0, v = n;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return (v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)) + " " + u[i];
  }
  function fmtDate(s) {
    if (!s) return "";
    var d = new Date(s);
    return isNaN(d) ? s.slice(0, 10) : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }
  function repoPath(rel) {
    return rel.split("/").map(encodeURIComponent).join("/");
  }
  function fileUrl(e, f) { return RAW + repoPath(e.folder + "assets/" + f.name); }
  function folderUrl(e) { return REPO + "/tree/main/" + repoPath(e.folder); }
  function highlight(text, q) {
    var t = esc(text);
    if (!q) return t;
    var idx = t.toLowerCase().indexOf(esc(q).toLowerCase());
    if (idx < 0) return t;
    return t.slice(0, idx) + "<mark>" + t.slice(idx, idx + q.length) + "</mark>" + t.slice(idx + q.length);
  }

  /* ---------- filtering / sorting ---------- */
  function visible() {
    var q = state.q.trim().toLowerCase();
    var list = entries.filter(function (e) {
      if (state.version && e.version !== state.version) return false;
      if (!q) return true;
      var hay = [e.title, e.author, (e.tags || []).join(" "), e.description || ""].join(" ").toLowerCase();
      return hay.indexOf(q) !== -1;
    });
    if (state.sort === "newest") list.sort(function (a, b) { return (b.created_at || "").localeCompare(a.created_at || ""); });
    else if (state.sort === "oldest") list.sort(function (a, b) { return (a.created_at || "").localeCompare(b.created_at || ""); });
    else if (state.sort === "title") list.sort(function (a, b) { return a.title.localeCompare(b.title); });
    else if (state.sort === "largest") list.sort(function (a, b) { return (b.bytes || 0) - (a.bytes || 0); });
    return list;
  }

  /* ---------- grid rendering ---------- */
  function card(e) {
    var img = e.preview
      ? '<img src="previews/' + esc(e.preview) + '" alt="Map preview: ' + esc(e.title) + '" loading="lazy" class="card-preview w-full rounded-t-xl bg-stone-950" />'
      : '<div class="card-preview grid w-full place-items-center rounded-t-xl bg-stone-950 text-xs text-stone-600">No preview yet</div>';
    var tags = (e.tags || []).slice(0, 3).map(function (t) {
      return '<span class="rounded-full bg-stone-800 px-2 py-0.5 text-[11px] text-stone-400">' + esc(t) + "</span>";
    }).join("");
    var biggest = e.files.slice().sort(function (a, b) { return b.bytes - a.bytes; })[0];
    return '<article class="group flex flex-col overflow-hidden rounded-xl border border-stone-800 bg-stone-900/60 transition hover:border-stone-600">' +
      '<button type="button" data-open="' + e.id + '" class="block w-full text-left" aria-label="Open ' + esc(e.title) + '">' + img + "</button>" +
      '<div class="flex flex-1 flex-col gap-2 p-4">' +
      '<div class="flex items-start justify-between gap-2">' +
      '<h2 class="min-w-0 text-sm font-semibold leading-snug text-stone-100"><button type="button" data-open="' + e.id + '" class="text-left hover:text-amber-300">' + highlight(e.title, state.q) + "</button></h2>" +
      '<span class="shrink-0 rounded-md bg-amber-950 px-2 py-0.5 text-[11px] font-semibold text-amber-400 ring-1 ring-amber-800">' + esc(e.version) + "</span>" +
      "</div>" +
      '<p class="line-clamp-2 text-xs leading-relaxed text-stone-400">' + esc(e.description || "") + "</p>" +
      '<div class="flex flex-wrap gap-1.5">' + tags + "</div>" +
      '<div class="mt-auto flex items-center justify-between gap-2 pt-2 text-xs text-stone-500">' +
      "<span>" + esc(e.author || "") + (e.created_at ? " · " + fmtDate(e.created_at) : "") + "</span>" +
      "<span>" + e.files.length + " file" + (e.files.length === 1 ? "" : "s") + " · " + fmtBytes(e.bytes) + "</span>" +
      "</div>" +
      '<div class="flex gap-2">' +
      '<button type="button" data-open="' + e.id + '" class="flex-1 rounded-lg border border-stone-700 px-3 py-2 text-xs font-semibold text-stone-200 hover:bg-stone-800">Preview</button>' +
      (biggest ? '<a href="' + esc(fileUrl(e, biggest)) + '" download class="flex-1 rounded-lg bg-amber-600 px-3 py-2 text-center text-xs font-semibold text-white hover:bg-amber-500">Download' + (e.files.length > 1 ? " largest" : "") + "</a>" : "") +
      "</div></div></article>";
  }

  function render() {
    var list = visible();
    countEl.textContent = list.length === entries.length
      ? entries.length + " maps in the archive"
      : list.length + " of " + entries.length + " maps";
    emptyEl.classList.toggle("hidden", list.length > 0);
    grid.innerHTML = list.map(card).join("");
  }

  /* ---------- detail modal ---------- */
  var modal = document.getElementById("modal");
  var modalImg = document.getElementById("modal-img");
  var stage = document.getElementById("preview-stage");
  var zoom = { scale: 1, x: 0, y: 0 };
  var current = null;

  function applyZoom() {
    modalImg.style.transform = "translate(-50%, -50%) translate(" + zoom.x + "px," + zoom.y + "px) scale(" + zoom.scale + ")";
  }
  /* Fit the preview to the stage (upscale small maps, cap at 3x so they stay crisp). */
  function resetZoom() {
    if (!modalImg.naturalWidth) { zoom = { scale: 1, x: 0, y: 0 }; applyZoom(); return; }
    var r = stage.getBoundingClientRect();
    var fit = Math.min(r.width / modalImg.naturalWidth, r.height / modalImg.naturalHeight);
    zoom = { scale: Math.min(Math.max(fit, 0.5), 3), x: 0, y: 0 };
    applyZoom();
  }

  function openModal(id) {
    var e = entries.find(function (x) { return String(x.id) === String(id); });
    if (!e) return;
    current = e;
    document.getElementById("modal-title").textContent = e.title;
    document.getElementById("modal-meta").textContent =
      "Version " + e.version + " · by " + (e.author || "unknown") + (e.created_at ? " · " + fmtDate(e.created_at) : "") +
      " · " + e.files.length + " file" + (e.files.length === 1 ? "" : "s") + " · " + fmtBytes(e.bytes);
    var noPrev = document.getElementById("modal-no-preview");
    if (e.preview) {
      modalImg.onload = resetZoom;
      modalImg.src = "previews/" + e.preview;
      modalImg.alt = "Map preview: " + e.title;
      modalImg.classList.remove("hidden");
      noPrev.classList.add("hidden");
      noPrev.classList.remove("grid");
      if (modalImg.complete && modalImg.naturalWidth) resetZoom();
    } else {
      modalImg.removeAttribute("src");
      modalImg.classList.add("hidden");
      noPrev.classList.remove("hidden");
      noPrev.classList.add("grid");
    }
    resetZoom();
    document.getElementById("modal-desc").textContent = e.description || "No description was posted with this map.";
    document.getElementById("modal-tags").innerHTML = (e.tags || []).map(function (t) {
      return '<span class="rounded-full bg-stone-800 px-2.5 py-1 text-xs text-stone-300">' + esc(t) + "</span>";
    }).join("");
    document.getElementById("modal-files").innerHTML = e.files.map(function (f) {
      return '<li class="flex items-center justify-between gap-3 px-3 py-2.5 text-sm">' +
        '<span class="min-w-0 truncate text-stone-200">' + esc(f.name) + ' <span class="text-stone-500">· ' + fmtBytes(f.bytes) + "</span></span>" +
        '<a href="' + esc(fileUrl(e, f)) + '" download class="shrink-0 rounded-md bg-amber-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-amber-500">Download</a></li>';
    }).join("");
    document.getElementById("modal-thread").href = e.thread_url;
    document.getElementById("modal-folder").href = folderUrl(e);
    modal.classList.remove("hidden");
    document.body.style.overflow = "hidden";
  }
  function closeModal() {
    modal.classList.add("hidden");
    document.body.style.overflow = "";
    current = null;
  }

  document.addEventListener("click", function (ev) {
    var t = ev.target.closest("[data-open]");
    if (t) { openModal(t.getAttribute("data-open")); return; }
  });
  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("modal-backdrop").addEventListener("click", closeModal);
  document.addEventListener("keydown", function (ev) { if (ev.key === "Escape") closeModal(); });
  document.getElementById("zoom-in").addEventListener("click", function () { zoom.scale = Math.min(6, zoom.scale * 1.4); applyZoom(); });
  document.getElementById("zoom-out").addEventListener("click", function () { zoom.scale = Math.max(0.5, zoom.scale / 1.4); applyZoom(); });
  document.getElementById("zoom-reset").addEventListener("click", resetZoom);

  stage.addEventListener("wheel", function (ev) {
    if (!current || !current.preview) return;
    ev.preventDefault();
    var factor = ev.deltaY < 0 ? 1.15 : 1 / 1.15;
    zoom.scale = Math.min(6, Math.max(0.5, zoom.scale * factor));
    applyZoom();
  }, { passive: false });

  var dragging = null;
  stage.addEventListener("pointerdown", function (ev) {
    dragging = { x: ev.clientX - zoom.x, y: ev.clientY - zoom.y };
    stage.setPointerCapture(ev.pointerId);
  });
  stage.addEventListener("pointermove", function (ev) {
    if (!dragging) return;
    zoom.x = ev.clientX - dragging.x;
    zoom.y = ev.clientY - dragging.y;
    applyZoom();
  });
  ["pointerup", "pointercancel"].forEach(function (evt) {
    stage.addEventListener(evt, function () { dragging = null; });
  });

  /* ---------- controls ---------- */
  var debounce;
  searchEl.addEventListener("input", function () {
    clearTimeout(debounce);
    debounce = setTimeout(function () { state.q = searchEl.value; render(); }, 150);
  });
  versionEl.addEventListener("change", function () { state.version = versionEl.value; render(); });
  sortEl.addEventListener("change", function () { state.sort = sortEl.value; render(); });
  document.getElementById("clear-filters").addEventListener("click", function () {
    state.q = ""; state.version = ""; state.sort = "newest";
    searchEl.value = ""; versionEl.value = ""; sortEl.value = "newest";
    render();
  });

  /* ---------- load ---------- */
  fetch("index.json")
    .then(function (r) { if (!r.ok) throw new Error("index.json: " + r.status); return r.json(); })
    .then(function (data) {
      entries = data.entries || [];
      var stats = data.stats || {};
      document.querySelector('[data-stat="entries"]').textContent = stats.entries || entries.length;
      document.querySelector('[data-stat="files"]').textContent = stats.files || "—";
      document.querySelector('[data-stat="bytes"]').textContent = stats.bytes_human || "—";
      document.querySelector('[data-stat="previews"]').textContent = stats.previews || "—";
      var versions = Array.from(new Set(entries.map(function (e) { return e.version; }))).sort(function (a, b) {
        if (a === "Unknown") return 1;
        if (b === "Unknown") return -1;
        return a.localeCompare(b, undefined, { numeric: true });
      });
      versions.forEach(function (v) {
        var o = document.createElement("option");
        o.value = v; o.textContent = "Version " + v;
        versionEl.appendChild(o);
      });
      render();
    })
    .catch(function (err) {
      countEl.textContent = "Could not load the map index. " + err.message;
    });
})();
