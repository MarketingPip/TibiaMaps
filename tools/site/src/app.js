/* TibiaMaps Archive — client-side browser.
   No framework: the dataset is a single index.json; everything else is
   filtering, sorting and a pan/zoom, per-floor preview modal. */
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
    return isNaN(d) ? s.slice(0, 10)
      : d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }
  function repoPath(rel) { return rel.split("/").map(encodeURIComponent).join("/"); }
  function fileUrl(e, f) { return RAW + repoPath(e.folder + "assets/" + f.name); }
  function folderUrl(e) { return REPO + "/tree/main/" + repoPath(e.folder); }

  /* Titles arrive as raw forum thread titles: "[10.98] Island of Y",
     "Custom City … | Free Release". Strip the version duplication (the
     badge already says it) and release boilerplate. */
  function cleanTitle(e) {
    var t = String(e.title || "").trim();
    t = t.replace(/^\[[^\]]{1,24}\]\s*/, "");
    t = t.replace(/\s*\|\s*free release\s*$/i, "");
    if (e.version && e.version !== "Unknown") {
      var v = e.version.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      t = t.replace(new RegExp("^" + v + "\\s+[-–—:]?\\s*", "i"), "");
    }
    return t.trim() || e.title;
  }
  /* "8.60", "8.6" and "7.40"/"7.4" are the same version; group them so
     the filter doesn't fragment. Display uses the canonical form. */
  function versionKey(v) {
    v = String(v || "Unknown").trim();
    var m = v.match(/^(\d+)\.(\d+)$/);
    if (m) return m[1] + "." + (m[2].replace(/0+$/, "") || "0");
    return v;
  }
  /* Many entries have version "Unknown" but a version tag ("8.6");
     use it for the badge, meta line and filter grouping. */
  function effectiveVersion(e) {
    if (e.version && e.version !== "Unknown") return versionKey(e.version);
    var tag = (e.tags || []).find(function (t) { return /^\d+\.\d+$/.test(t.trim()); });
    return tag ? versionKey(tag) : "Unknown";
  }
  function cleanDesc(e) {
    var d = String(e.description || "").trim();
    d = d.replace(/\s*Attachments\b[\s\S]*$/i, "").trim();
    return d || "No description was posted with this map.";
  }
  function highlight(text, q) {
    var t = esc(text);
    if (!q) return t;
    var idx = t.toLowerCase().indexOf(esc(q).toLowerCase());
    if (idx < 0) return t;
    return t.slice(0, idx) + "<mark>" + t.slice(idx, idx + q.length) + "</mark>" + t.slice(idx + q.length);
  }

  /* Preview sources: v2 entries carry previews:[{z,src}] and
     preview = "previews/<id>/z7.png"; legacy entries carry
     preview = "<id>.png". Normalize both to a site-relative src. */
  function previewSrc(e) {
    if (!e.preview) return null;
    return e.preview.indexOf("previews/") === 0 ? e.preview : "previews/" + e.preview;
  }
  function floorsOf(e) {
    if (Array.isArray(e.previews) && e.previews.length) {
      return e.previews.slice().sort(function (a, b) { return a.z - b.z; });
    }
    var src = previewSrc(e);
    return src ? [{ z: 7, src: src }] : [];
  }
  function floorLabel(z) {
    if (z === 7) return "7 · Surface";
    if (z < 7) return z + " · " + (7 - z) + (7 - z === 1 ? " floor" : " floors") + " above";
    return z + " · " + (z - 7) + (z - 7 === 1 ? " floor" : " floors") + " below";
  }

  /* ---------- filtering / sorting ---------- */
  function visible() {
    var q = state.q.trim().toLowerCase();
    var list = entries.filter(function (e) {
      if (state.version && effectiveVersion(e) !== state.version) return false;
      if (!q) return true;
      var hay = [e.title, e.author, (e.tags || []).join(" "), e.description || ""].join(" ").toLowerCase();
      return hay.indexOf(q) !== -1;
    });
    if (state.sort === "newest") list.sort(function (a, b) { return (b.created_at || "").localeCompare(a.created_at || ""); });
    else if (state.sort === "oldest") list.sort(function (a, b) { return (a.created_at || "").localeCompare(b.created_at || ""); });
    else if (state.sort === "title") list.sort(function (a, b) { return cleanTitle(a).localeCompare(cleanTitle(b)); });
    else if (state.sort === "largest") list.sort(function (a, b) { return (b.bytes || 0) - (a.bytes || 0); });
    return list;
  }

  /* ---------- grid rendering ---------- */
  function card(e) {
    var title = cleanTitle(e);
    var src = previewSrc(e);
    var floors = floorsOf(e);
    var preview = src
      ? '<img src="' + esc(src) + '" alt="Minimap preview: ' + esc(title) + '" loading="lazy" class="card-preview" />'
      : '<div class="card-no-preview">No preview yet</div>';
    var tags = (e.tags || [])
      .filter(function (t) { return versionKey(t) !== effectiveVersion(e); })
      .slice(0, 3)
      .map(function (t) { return '<span class="tag">' + esc(t) + "</span>"; })
      .join("");
    var biggest = e.files.slice().sort(function (a, b) { return b.bytes - a.bytes; })[0];
    return '<article class="card" data-card="' + e.id + '">' +
      '<div class="card-preview-wrap">' + preview +
        (effectiveVersion(e) !== "Unknown"
          ? '<span class="chip chip-version">' + esc(effectiveVersion(e)) + "</span>" : "") +
        (floors.length > 1 ? '<span class="chip chip-floors">' + floors.length + " floors</span>" : "") +
      "</div>" +
      '<div class="card-body">' +
        '<h2 class="card-title"><button type="button" data-open="' + e.id + '" aria-label="Open ' + esc(title) + '">' +
          highlight(title, state.q) + "</button></h2>" +
        '<p class="card-meta"><span class="by">' + esc(e.author || "Unknown author") + "</span>" +
          (e.created_at ? " · " + fmtDate(e.created_at) : "") + "</p>" +
        (tags ? '<div class="tags">' + tags + "</div>" : "") +
        '<div class="card-foot">' +
          "<span>" + e.files.length + " file" + (e.files.length === 1 ? "" : "s") + " · " + fmtBytes(e.bytes) + "</span>" +
          (biggest
            ? '<a class="download-link" href="' + esc(fileUrl(e, biggest)) + '" download>Download' +
              (e.files.length > 1 ? " largest" : "") + " ↓</a>"
            : "") +
        "</div>" +
      "</div></article>";
  }

  function render() {
    var list = visible();
    countEl.textContent = list.length === entries.length
      ? entries.length + " maps"
      : list.length + " of " + entries.length + " maps";
    emptyEl.classList.toggle("hidden", list.length > 0);
    grid.innerHTML = list.map(card).join("");
  }

  /* ---------- detail modal ---------- */
  var modal = document.getElementById("modal");
  var modalImg = document.getElementById("modal-img");
  var stage = document.getElementById("preview-stage");
  var floorBar = document.getElementById("floor-bar");
  var floorButtons = document.getElementById("floor-buttons");
  var floorLabelEl = document.getElementById("floor-label");
  var zoom = { scale: 1, x: 0, y: 0 };
  var current = null;
  var currentFloors = [];
  var currentFloorIdx = 0;
  var lastFocus = null;

  function applyZoom() {
    modalImg.style.transform =
      "translate(-50%, -50%) translate(" + zoom.x + "px," + zoom.y + "px) scale(" + zoom.scale + ")";
  }
  /* Fit the preview to the stage (upscale small maps, cap at 3x). */
  function resetZoom() {
    if (!modalImg.naturalWidth) { zoom = { scale: 1, x: 0, y: 0 }; applyZoom(); return; }
    var r = stage.getBoundingClientRect();
    var fit = Math.min(r.width / modalImg.naturalWidth, r.height / modalImg.naturalHeight);
    zoom = { scale: Math.min(Math.max(fit, 0.4), 3), x: 0, y: 0 };
    applyZoom();
  }

  function renderFloorButtons() {
    floorButtons.innerHTML = currentFloors.map(function (f, i) {
      return '<button type="button" class="floor-btn" data-floor="' + i + '" aria-pressed="' +
        (i === currentFloorIdx) + '" aria-label="Floor ' + esc(floorLabel(f.z)) + '" title="' +
        esc(floorLabel(f.z)) + '">' + f.z + "</button>";
    }).join("");
    var cur = currentFloors[currentFloorIdx];
    floorLabelEl.textContent = cur ? floorLabel(cur.z) : "";
    floorBar.classList.toggle("hidden", currentFloors.length < 2);
  }

  /* Switch floor without touching pan/zoom, so the same spot stays
     in view while moving between levels. */
  function setFloor(idx) {
    if (!currentFloors.length) return;
    currentFloorIdx = Math.max(0, Math.min(currentFloors.length - 1, idx));
    var f = currentFloors[currentFloorIdx];
    modalImg.src = f.src;
    modalImg.alt = "Minimap preview, floor " + f.z + ": " + cleanTitle(current);
    renderFloorButtons();
  }
  function stepFloor(dir) { setFloor(currentFloorIdx + dir); }

  function openModal(id) {
    var e = entries.find(function (x) { return String(x.id) === String(id); });
    if (!e) return;
    current = e;
    lastFocus = document.activeElement;
    document.getElementById("modal-title").textContent = cleanTitle(e);
    document.getElementById("modal-meta").textContent =
      (effectiveVersion(e) !== "Unknown" ? "Version " + effectiveVersion(e) + " · " : "") + "by " + (e.author || "unknown") +
      (e.created_at ? " · " + fmtDate(e.created_at) : "") +
      " · " + e.files.length + " file" + (e.files.length === 1 ? "" : "s") +
      " · " + fmtBytes(e.bytes);

    currentFloors = floorsOf(e);
    var noPrev = document.getElementById("modal-no-preview");
    if (currentFloors.length) {
      /* Default floor = the one the card showed (surface when present). */
      var defSrc = previewSrc(e);
      var defIdx = currentFloors.findIndex(function (f) { return f.src === defSrc; });
      if (defIdx < 0) defIdx = currentFloors.findIndex(function (f) { return f.z === 7; });
      currentFloorIdx = defIdx < 0 ? 0 : defIdx;
      modalImg.classList.remove("hidden");
      noPrev.classList.add("hidden");
      modalImg.onload = function () { if (!zoom.touched) resetZoom(); };
      zoom = { scale: 1, x: 0, y: 0, touched: false };
      setFloor(currentFloorIdx);
      if (modalImg.complete && modalImg.naturalWidth) resetZoom();
    } else {
      modalImg.removeAttribute("src");
      modalImg.classList.add("hidden");
      noPrev.classList.remove("hidden");
      renderFloorButtons();
    }

    document.getElementById("modal-desc").textContent =
      cleanDesc(e);
    document.getElementById("modal-tags").innerHTML = (e.tags || []).map(function (t) {
      return '<span class="tag">' + esc(t) + "</span>";
    }).join("");
    document.getElementById("modal-files").innerHTML = e.files.map(function (f) {
      return '<li><span class="file-name">' + esc(f.name) +
        '<span class="file-size">' + fmtBytes(f.bytes) + "</span></span>" +
        '<a class="download-link" href="' + esc(fileUrl(e, f)) + '" download>Download ↓</a></li>';
    }).join("");
    document.getElementById("modal-thread").href = e.thread_url;
    document.getElementById("modal-folder").href = folderUrl(e);
    modal.classList.remove("hidden");
    document.body.style.overflow = "hidden";
    document.querySelector(".modal-panel").focus({ preventScroll: true });
  }
  function closeModal() {
    modal.classList.add("hidden");
    document.body.style.overflow = "";
    current = null;
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  document.addEventListener("click", function (ev) {
    var floorBtn = ev.target.closest("[data-floor]");
    if (floorBtn) { setFloor(Number(floorBtn.getAttribute("data-floor"))); return; }
    var open = ev.target.closest("[data-open]");
    if (open) { openModal(open.getAttribute("data-open")); return; }
    /* Whole card clickable, except its download link. */
    var cardEl = ev.target.closest("[data-card]");
    if (cardEl && !ev.target.closest("a")) openModal(cardEl.getAttribute("data-card"));
  });
  document.getElementById("modal-close").addEventListener("click", closeModal);
  document.getElementById("modal-backdrop").addEventListener("click", closeModal);
  document.getElementById("floor-prev").addEventListener("click", function () { stepFloor(-1); });
  document.getElementById("floor-next").addEventListener("click", function () { stepFloor(1); });
  document.addEventListener("keydown", function (ev) {
    if (!current) return;
    if (ev.key === "Escape") closeModal();
    else if (ev.key === "]" || ev.key === "ArrowDown") { ev.preventDefault(); stepFloor(1); }
    else if (ev.key === "[" || ev.key === "ArrowUp") { ev.preventDefault(); stepFloor(-1); }
  });
  document.getElementById("zoom-in").addEventListener("click", function () {
    zoom.touched = true; zoom.scale = Math.min(8, zoom.scale * 1.4); applyZoom();
  });
  document.getElementById("zoom-out").addEventListener("click", function () {
    zoom.touched = true; zoom.scale = Math.max(0.2, zoom.scale / 1.4); applyZoom();
  });
  document.getElementById("zoom-reset").addEventListener("click", function () {
    zoom.touched = false; resetZoom();
  });

  stage.addEventListener("wheel", function (ev) {
    if (!current || !currentFloors.length) return;
    ev.preventDefault();
    zoom.touched = true;
    var factor = ev.deltaY < 0 ? 1.15 : 1 / 1.15;
    zoom.scale = Math.min(8, Math.max(0.2, zoom.scale * factor));
    applyZoom();
  }, { passive: false });

  var dragging = null;
  stage.addEventListener("pointerdown", function (ev) {
    dragging = { x: ev.clientX - zoom.x, y: ev.clientY - zoom.y };
    stage.setPointerCapture(ev.pointerId);
  });
  stage.addEventListener("pointermove", function (ev) {
    if (!dragging) return;
    zoom.touched = true;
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
    debounce = setTimeout(function () { state.q = searchEl.value; render(); }, 120);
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

      var counts = {};
      entries.forEach(function (e) {
        var k = effectiveVersion(e);
        counts[k] = (counts[k] || 0) + 1;
      });
      Object.keys(counts).sort(function (a, b) {
        if (a === "Unknown") return 1;
        if (b === "Unknown") return -1;
        return a.localeCompare(b, undefined, { numeric: true });
      }).forEach(function (v) {
        var o = document.createElement("option");
        o.value = v;
        o.textContent = (v === "Unknown" ? "Unknown version" : "Version " + v) + " (" + counts[v] + ")";
        versionEl.appendChild(o);
      });
      render();
    })
    .catch(function (err) {
      countEl.textContent = "Could not load the map index. " + err.message;
    });
})();
