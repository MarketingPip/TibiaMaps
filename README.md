# TibiaMaps — OTLand maps archive

An archive of maps from the OTLand Maps forum
(https://otland.net/forums/maps.50/), preserved because these files
keep disappearing from their original hosts.

- **514 entries · 612 unique map files · 1.3 GB**
- Layout: `versions/<client-version>/<thread-id>-<slug>/` — each entry
  has `README.md`, `entry.json` (title, author, thread link,
  description, tags, files + sha256) and `assets/` with the map files.
- `CATALOG.md` / `catalog.json` — master index.
- `threads.json` — machine-readable dataset for the archive website
  (title, author, description, thread link, download links).

Maps only: a file is here because it is a `.otbm` map, or an archive
containing one (or old-format `.MAP` files). Editors, servers, tools,
screenshots and server data were excluded.

Collected 2026-11-09 with
[otdl](https://otland.net/) tooling; see `CATALOG.md` for the per-entry
sources. Original threads remain the source of truth — each entry links
back to its OTLand thread.
