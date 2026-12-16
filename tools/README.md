# tools

Source that produced this archive, kept with the maps so the collection is reproducible.

- `otdl/` — OTLand collector/archiver: walks forum thread lists, extracts download
  links (Mega, MediaFire, Drive, GitHub, attachments, mirrors), downloads in
  parallel with a crash-safe ledger, hash-verifies, and files each entry into the
  `versions/…/assets/` layout in this repo. See `otdl/README.md`.
- `site/` — source for the GitHub Pages browse/search site in `docs/`
  (`src/`, `build.mjs`, `verify-site.mjs`). Build output is `docs/` at repo root.
- `scripts/` — bulk-upload and preview-rendering scripts used to publish the archive.
- `notes/` — collection plan, link map, and review/eval notes from the original run.

Not included: session cookies / login helpers, collector archive output and state
(superseded by the catalog in this repo), `node_modules`, and caches — all
regenerable or private. Test fixtures have token values redacted.

Preview rendering v2 (`scripts/make_previews_v2.py` + `scripts/otbm_minimap.c` +
`scripts/minimap_fallback.json`) renders every floor of every map as a proper
minimap PNG (water-filled void, dominant-color downsampling); the site modal
switches floors. `notes/canary-render/` holds the Leaflet tile-bake experiment
for flagship maps.
