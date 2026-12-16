# mehah/otclient editor build — BUILD LOG

Started: 2026-11-11 ~19:00 EST. Goal: build opentibiabr/otclient 4.2 from source
with `-DTOGGLE_FRAMEWORK_EDITOR=ON`, then run `--dump-dat-to-json` on the
Olympic modern .dat (things/800) and the 8.60 control (things/860).
Background: see RESULTS.md in this dir. Workdir: `~/workspace/tibiamaps/map-tools/datdump-test/`
(new subdirs: `vcpkg/`, `build/`).

## Starting state (verified on disk, 2026-11-11 19:00 EST)
- otclient-src/: 4.2-tag checkout present (commit def57c1 per RESULTS.md).
- workdir/data/things/800/Tibia.dat = 2,077,095 B (Olympic modern .dat).
- workdir/data/things/860/Tibia.dat = 304,781 B (8.60 control).
- Disk: 119 GB free. Memory: 7.7 Gi total, 7.3 Gi used, 141 Mi free,
  476 Mi available; swap 1.0 Gi (333 Mi used). 4 CPUs visible (~1.5 shared).
  cmake 3.28.3, g++ 13.3.0. NO ninja, vcpkg, or docker.
- Plan: -j2 max, -j1 if OOM pressure. No parallel heavy jobs.

## Step 0 — inspect presets / vcpkg manifest
- Presets: `linux-release` (Ninja, RelWithDebInfo, triplet x64-linux, tests OFF,
  `OPTIONS_ENABLE_CCACHE=ON`, `SPEED_UP_BUILD_UNITY=ON`). No `linux` preset
  sets `TOGGLE_FRAMEWORK_EDITOR` — confirmed at src/CMakeLists.txt:12
  (`option(TOGGLE_FRAMEWORK_EDITOR ... OFF)`), :87-88 (adds `-DFRAMEWORK_EDITOR`),
  datdump.cpp compiled unconditionally at :454. `main.cpp:166-167` calls
  `datdump::parseRequest` only inside `#ifdef FRAMEWORK_EDITOR`.
- vcpkg.json: ~30 deps (asio, abseil, cpp-httplib, cppcodec, discord-rpc,
  liblzma, libarchive, libobfuscate, libogg, libpng+apng, libvorbis,
  nlohmann-json, openal-soft, openssl, parallel-hashmap, physfs, protobuf,
  pugixml, stduuid, stb, zlib, bshoshany-thread-pool, fmt, ixwebsocket,
  spdlog, utfcpp, freetype, inih+cpp, luajit, opengl, glew). Baseline
  9eec002df1cd109f8f104cd966a763daf9751489 — present in clone.
- CCACHE: `find_program(CCACHE ccache)` guarded — safe if absent.
- datdump output schema (src/tools/datdump.cpp): per item `groundSpeed`
  (number or "none"), `minimapColor` (number or "none"), flags incl.
  `ground`; root has `datSignature`, `contentRevision`, `clientVersion`;
  categories items/creatures/effects/missiles. `--dump-dat-to-json=<ver>`
  reads `data/things/<ver>/Tibia.dat` relative to workdir.

## Step 1 — vcpkg bootstrap: DONE (2026-11-11 ~19:05 EST)
- `git clone https://github.com/microsoft/vcpkg.git vcpkg` (full clone,
  191 MB, ~4.5 min). HEAD b58529e33332fbb6dfe20317a82009b78ceeab36 (2026-11-11).
- `./bootstrap-vcpkg.sh` exit 0 (~5 s, downloaded prebuilt binary).
  `vcpkg --version`: 2026-10-29-139f2e53438b1529e178f6295bc563f4e0de734f.
- Toolchain file: `vcpkg/scripts/buildsystems/vcpkg.cmake` (exists).
- ninja-build 1.11.1 installed via apt (preset generator is Ninja).

## Step 2 — configure (running)
- Command (from otclient-src/, VCPKG_ROOT=datdump-test/vcpkg,
  VCPKG_MAX_CONCURRENCY=2, VCPKG_DISABLE_METRICS=1):
  `cmake --preset linux-release -B <datdump-test>/build -DTOGGLE_FRAMEWORK_EDITOR=ON -DSPEED_UP_BUILD_UNITY=OFF`
  (unity OFF: per-TU memory safety on a 7.7 GB box; linux-debug preset also
  sets it OFF, so the project supports it. -B overrides the preset's
  binaryDir to keep the build under datdump-test/.)
- Log: `datdump-test/configure.log`. This step runs the vcpkg manifest
  install (~30 ports, from source, no binary cache) — expect 1-2 h.
- 00:05 UTC: configure FAILED fast (exit 1) — `otclient-src` was a SPARSE
  checkout (cone mode, only /data /mods /modules /src) left over from the
  release-binary test, so `cmake/SharedBuildCache.cmake` and
  `overlay-ports/` (referenced by vcpkg-configuration.json) were missing
  on disk. Fix: `git sparse-checkout disable` (exit 0, full tree now 98 MB).
  The "Ninja not found" error in that log was a cascade of the aborted
  `project()` call — /usr/bin/ninja 1.11.1 exists.
- 00:05 UTC: configure relaunched (same command, stale build/ removed).
  00:07 UTC: vcpkg manifest install running — 46 packages, currently 3/46
  (abseil building). Memory improved to 1,764 Mi available (other work
  finished).
- 00:14 UTC: **VM restarted** (uptime reset, new runtime cell). Configure
  died mid-flight at package 15/46 (freetype building; log mtime 00:14:04,
  92,500 B). No cmake/vcpkg processes remain. vcpkg manifest installs are
  resumable — relaunching the same configure command; installed packages
  (1-14) should be skipped, freetype's partial buildtree reused/cleaned by
  vcpkg.
- 00:15 UTC: configure relaunched (append to configure.log). vcpkg resumed
  cleanly at 15/46 (freetype) and reached glew before failing — see below.
- 00:19 UTC: configure FAILED again (exit 1) at **glew:x64-linux**.
  Root cause (glew/config-x64-linux-out.log): glew's configure runs
  `find_package(OpenGL)` and the system has NO OpenGL dev files:
  `Could NOT find OpenGL (missing: OPENGL_opengl_LIBRARY OPENGL_glx_LIBRARY
  OPENGL_INCLUDE_DIR)`. Runtime GL libs exist (libgl1, libglx-mesa0,
  mesa-dri) but no `libgl1-mesa-dev` — /usr/include/GL has only glx*.h
  protocol headers, no gl.h, no libGL.so. X11 dev headers ARE present
  (libx11-dev, libxext-dev). The vcpkg ninja tool itself works (1.13.2).
  Note: every port builds BOTH dbg and rel (log shows `-- Building
  x64-linux-dbg` then `-- Building x64-linux-rel` for each) despite
  VCPKG_BUILD_TYPE=release in the preset — doubles the port-build time.
- Also: the 00:14 restart wiped the apt-installed `ninja-build` (installed
  00:00) AND the apt package index (rootfs rebuild ships no Ubuntu index).
  `apt-get update` is currently held by the VM's own os-intent replay
  (PID 794, apt-get update, 0 CPU in 9:25 elapsed — blocked on network).
  Waiting for that lock before retrying
  `apt-get install -y ninja-build libgl1-mesa-dev`.
- 00:25 UTC: **Fix applied without apt** (one reasonable fix, per the brief).
  The text-expander prefix `/opt/snippet-gtk/usr` (survived the restart)
  holds complete Mesa dev files. Symlinked into the system (read-only use
  of the prefix, reversible):
  `/usr/include/GL/{gl.h,glx.h,glext.h,glcorearb.h,glxext.h}`,
  `/usr/include/{KHR,EGL}` (dir symlinks), and
  `/usr/lib/x86_64-linux-gnu/{libGL.so->libGL.so.1, libGLX.so->libGLX.so.0,
  libGLdispatch.so->libGLdispatch.so.0, libEGL.so->libEGL.so.1}`.
  Verified: test program including <GL/gl.h> + <GL/glx.h> compiles AND
  links with -lGL -lGLX. Caveat: if a later restart wipes /opt/snippet-gtk,
  these symlinks dangle and the fix must be repeated (or apt used then).
- Outer ninja: apt ninja is gone; using vcpkg's own downloaded ninja
  (`vcpkg/downloads/tools/ninja-1.13.2-linux/ninja`, verified 1.13.2) via
  `-DCMAKE_MAKE_PROGRAM` on the next configure, so the outer build no
  longer depends on apt.
- 00:27 UTC: configure relaunched with `-DCMAKE_MAKE_PROGRAM=~/...` —
  FAILED (exit 1) because CMake does not expand `~`; the path was taken
  literally. (Also: glew's configure now PASSED — OpenGL found — but the
  build then failed at `vcpkg_fixup_pkgconfig`: glew.pc `Requires: glu`
  and `glu.pc` was absent.)
- 00:29 UTC: GLU fixed without apt. No GLU anywhere on disk (no glu.h,
  no libGLU, no glu.pc; prefix has none; apt still stuck on PID 794).
  Downloaded official Ubuntu noble debs from archive.ubuntu.com
  (mirror.cogentco.com returns empty replies — same route issue stalling
  apt) and extracted with `dpkg -x` (no dpkg-db registration):
  libglu1-mesa + libglu1-mesa-dev 9.0.2-1.1build1 (glu.h, libGLU.so.1.3.1,
  libGLU.so, glu.pc), libgl-dev + libglx-dev 1.7.0-1build1 (real GL/gl.h,
  glx.h, glext.h, glcorearb.h, KHR/khrplatform.h, gl.pc, glx.pc — replaced
  the symlinks with real files). glu.pc needs `Requires.private: opengl`
  but no noble package ships opengl.pc (checked libgl-dev, libglx-dev,
  libglvnd-dev contents) — wrote the standard 10-line opengl.pc by hand
  (Version 1.7.0, Libs: -lGL). Verified: `pkg-config --exists glu` OK
  (9.0.2), `--exists opengl` OK (1.7.0), GL test program still compiles
  and links.
- 00:31 UTC: configure relaunched (absolute CMAKE_MAKE_PROGRAM path).
  **glew PASSED.** Next failure: **openssl:x64-linux BUILD_FAILED**
  (2.7 min) — `fatal error: error writing to /tmp/cc*.s: No space left
  on device`. /tmp is a 512 MB tmpfs, 100% full: /tmp/snippet-deb 247 MB
  + /tmp/deb-check 247 MB (other project staging — NOT deleted),
  /tmp/cloudflared 14 MB. Fix (no deletions): `TMPDIR` redirected to
  `datdump-test/tmp/` (workspace, 117 GB free); verified a cc compile
  with TMPDIR set works. All further build commands export TMPDIR.
- 00:34 UTC: configure relaunched with TMPDIR set. OpenSSL dbg+rel built
  (~20 min, the long pole so far) and installed ~00:55. 01:02 UTC: 6/25
  in this resume run (ixwebsocket, libiconv done; libxml2 building).
  Note: a CADO-NFS build (other agent's work, oasis-launcher) is also
  running and sharing the ~1.5 CPUs; memory has dipped to ~731 Mi
  available at times but no OOM so far.
- 01:18 UTC: configure FAILED again (exit 1) at **alsa:x64-linux**
  (openal-soft dependency): `vcpkg_run_autoreconf` failed — the VM had
  NO autotools (autoconf, automake, libtool, m4 all missing).
  Fix: apt was free by then (PID 794's update finished; 39 lists) and
  `apt-get install -y autoconf autoconf-archive automake libtool`
  SUCCEEDED (autoconf 2.71, automake 1.16.5, autoreconf, m4, libtoolize,
  autoconf-archive). Note: `which libtool` is empty on Debian — the
  binary is `libtoolize`; libtool 2.4.7 IS installed.
- Tried to also apt-install ninja-build + libgl1-mesa-dev +
  libglu1-mesa-dev for a clean registered state: FAILED — the Cogent
  mirror is nearly unusable through the proxy (647 kB in 6m14s, then
  "Connection failed" fetching libglx-dev). NOT needed: the extracted
  GL/GLU files still work (`pkg-config --exists glu` OK) and the outer
  build uses vcpkg's ninja via CMAKE_MAKE_PROGRAM. Skipped.
- 01:27 UTC: configure relaunched. alsa PASSED (autotools fix worked),
  openal-soft dbg built, rel building.
- 01:55 UTC: **SECOND VM restart** (uptime reset). Configure died during
  openal-soft rel build. The restart wiped EVERYTHING outside /home/hatch:
  apt-installed autoconf/automake/m4/ninja gone; the extracted GL/GLU
  files + symlinks + hand-written opengl.pc in /usr gone; the whole
  /opt/snippet-gtk prefix gone (as MEMORY.md warned); /tmp reset to empty
  (the 247 MB snippet-deb/deb-check staging was wiped by the restart,
  not by me). Workspace state SURVIVED (vcpkg, otclient-src, build/
  with 213 MB installed ports, 49 buildtrees). Lesson: after every
  restart, re-establish system prerequisites (autotools, GL/GLU) before
  relaunching; the vcpkg install itself resumes cleanly.
- 01:58 UTC: GL/GLU re-applied WITHOUT apt (archive.ubuntu.com is fast;
  Cogent mirror is the slow/broken one): re-downloaded the same 4 debs,
  `dpkg -x` into /, re-wrote opengl.pc, verified `pkg-config --exists
  glu/opengl` OK and a GL test program compiles+links.
- 02:01 UTC: autotools re-applied WITHOUT apt (the boot replay's apt-get
  was still grinding through its package list, lock held): downloaded
  m4, autoconf, automake, libtool, libltdl7, libltdl-dev from
  archive.ubuntu.com (correct paths from the noble Packages index:
  automake lives under pool/main/a/automake-1.16/, libtool under
  pool/main/libt/libtool/ and is _all.deb), `dpkg -x` into /,
  symlinked automake->automake-1.16. Verified: autoreconf 2.71,
  autoconf 2.71, automake 1.16.5, m4 1.4.19, libtoolize present.
  autoconf-archive NOT reinstalled (only needed if a remaining port's
  configure.ac uses AX_ macros; alsa is done).
- 02:02 UTC: configure relaunched. openal-soft rebuilt (dbg+rel),
  physfs + utf8-range done; 02:17 UTC on protobuf (5/10).
- Finding 02:47 UTC: **every port builds BOTH dbg and rel despite
  VCPKG_BUILD_TYPE=release in the preset.** CMakeCache.txt has
  `VCPKG_BUILD_TYPE:STRING=release`, but this vcpkg's toolchain file
  never references VCPKG_BUILD_TYPE — the preset cache var is not
  forwarded to the `vcpkg install` process (it would need the env var).
  NOT switching mid-flight: changing build type now risks ABI
  invalidation of the 37 installed ports. Cost is ~2x port-build time;
  accepted.
- 03:11 UTC: **THIRD VM restart** (uptime reset). Configure died during
  protobuf dbg build at 360/387 targets. Restarts now at ~00:14, 01:55,
  03:11 (intervals ~1h41m, ~1h16m) — shorter than a full protobuf
  dbg+rel cycle, so restarts are the binding constraint, not CPU.
  KEY: the protobuf buildtree SURVIVED intact (CMakeCache.txt,
  .ninja_log 360 entries, libprotobufd.a/libprotocd.a built, 1.7 GB) —
  BUT the retry did NOT resume incrementally: after relaunch the dbg
  ninja_log showed 22 entries (fresh). vcpkg wipes/recreates the port
  build dir on retry. So each restart costs the full in-progress port.
  Prerequisites re-applied in ~10 s via the extraction route (all 10
  debs re-downloaded from archive.ubuntu.com: 4 GL/GLU + m4, autoconf,
  automake, libtool, libltdl7, libltdl-dev; opengl.pc re-written).
- 03:20 UTC: **SWITCHED to release-only vcpkg builds.** Decisive test:
  `VCPKG_BUILD_TYPE=release vcpkg install --dry-run` (same manifest
  args as the toolchain uses) shows the 37 installed ports as "already
  installed" and only the 6 remaining ports (protobuf, pugixml, spdlog,
  stb, stduuid, utfcpp) to build — NO invalidation. The control dry run
  (no env var) shows the same 6 ports, so the env var only changes
  which configs each port builds, not the plan. Rationale: protobuf
  dbg+rel ~2h exceeds the ~1.3h restart interval, so it could never
  finish; release-only ~45 min fits. The preset's VCPKG_BUILD_TYPE
  cache var is ignored by the toolchain (never forwarded to the
  `vcpkg install` subprocess); the env var is the working route.
  Configure relaunched with VCPKG_BUILD_TYPE=release in the env.
- 03:25 UTC: **env var did NOT work either.** The relaunched configure
  (log line 2101 "Installing 1/6 protobuf", 2130 "-- Building
  x64-linux-dbg") is building debug again despite the env var — the
  vcpkg binary ignores VCPKG_BUILD_TYPE from the environment for the
  per-port build-type decision (the port's cmake decides from the
  CMake variable, which comes from the triplet file, not the env).
  FIX: edited the triplet in place —
  `vcpkg/triplets/x64-linux.cmake` gained `set(VCPKG_BUILD_TYPE
  release)` (orig saved at /tmp/x64-linux.cmake.orig; vcpkg AGENTS.md
  read — no conflict, no patches/PRs involved). Dry run with the edited
  triplet: plan UNCHANGED (same 6 ports to build, same `*` set as
  baseline), so the edit does not invalidate the 37 installed ports.
  Configure relaunched with the edited triplet; will verify protobuf
  builds release-only (no "-- Building x64-linux-dbg" line).
- 03:26 UTC: **the triplet edit DID work for release-only — and it was
  a mistake.** The relaunched configure showed "-- Building
  x64-linux-rel" (no dbg) — but the plan was 86 actions, not 6: the
  triplet is hashed into the ABI, so ALL 43 ports were invalidated
  (86 = 43 remove + 43 install). The dry-run had hidden this: its
  "will be built" list was still 6, but the `*` "Additional packages
  will be modified" set had silently grown to cover everything — the
  `*` set, not the build list, is the tell. Killed the run at 43/86
  (abseil mid-build); the removal phase had already deleted the whole
  installed tree (vcpkg_installed/x64-linux/{lib,include} empty, 120K
  left; status file has stale duplicates, only 2 "install ok installed").
  Triplet REVERTED (git diff clean). **Recovery: the default local
  binary cache at ~/.cache/vcpkg/archives/ holds 42 .zip archives
  (86 MB) submitted by the original installs** — with the triplet
  reverted the ABI is back to the original, so the 37 removed ports
  should restore from cache (extract, no compile) on the next
  configure. Only protobuf + the 5 never-installed ports should need
  source builds. Relaunching with the original triplet.
  LESSON: never edit the triplet mid-install; the dry-run's build list
  does not reveal ABI invalidation — check the `*` modified set.
- 03:28 UTC: **recovery CONFIRMED.** Relaunched configure restored
  "40 package(s) from /home/hatch/.cache/vcpkg/archives in 6.9 s"
  (lib/ back to 125 libs incl. abseil). The earlier "Restored 0"
  lines were dry-run probes, not the real install. Plan is 48 items,
  now at 43/48 protobuf building dbg again. The triplet-edit detour
  cost ~15 min and no lasting damage. Back to the pre-detour state:
  protobuf dbg+rel is the remaining long pole.
- 03:54 UTC: **FOURTH VM restart** (uptime reset; intervals now
  1h41m, 1h16m, 43m — shortening). It hit 1 min into protobuf's
  release build: debug had COMPLETED (libprotocd.a 496 MB, 03:49;
  dbg ninja_log at install phase, 361/387) and release had 3 targets
  done. vcpkg restarts a killed port from scratch, so the next retry
  would redo dbg+rel (~1h) against a ~45-75 min restart interval —
  protobuf may never finish both configs. **DECISION: drop protobuf
  from this build.** Evidence: datdump.cpp includes only thingtype/
  thingtypemanager/game/lua/json — no protobuf; all protobuf use in
  src/client + src/framework is `#ifdef FRAMEWORK_PROTOBUF`, and
  otclient links only `protobuf::libprotobuf` (runtime) for the
  appearances.proto game feature, not for .dat parsing. The portfile
  builds libprotoc unconditionally when TARGET==HOST, so no manifest
  flag can shrink it. Change (local, uncommitted, documented):
  `otclient-src/vcpkg.json` — removed `"protobuf"` (32→31 deps,
  orig at /tmp/vcpkg.json.orig) — and configure gains
  `-DTOGGLE_FRAMEWORK_PROTOBUF=OFF`. The resulting binary lacks the
  appearances-protobuf game feature; the datdump is unaffected.
  This also makes the pipeline restart-safe: the remaining 5 ports
  (pugixml, spdlog, stb, stduuid, utfcpp) are small, and the otclient
  build itself is plain ninja (incremental, nothing wipes it).
  Prerequisites re-applied after the restart (same 10-deb extraction
  route, ~12 s).
- 03:56 UTC: **CONFIGURE SUCCEEDED** (70.7 s, exit 0). Manifest
  install built only the 5 remaining ports (pugixml, spdlog, stb,
  stduuid, utfcpp); protobuf gone from the plan. CMakeCache confirms
  TOGGLE_FRAMEWORK_EDITOR=ON, TOGGLE_FRAMEWORK_PROTOBUF=OFF.
  Build files written to datdump-test/build/.

## 2026-11-12 04:36 UTC — wire-100/150 diagnosis (Python) + C++ patch

### Python diagnostic: payload values (scratch/datdiag.py, new scan)
- Ran a payload-value scan over the whole Olympic .dat with the exact-EOF parser
  (version 1041, wire 100 + 150 as 1-byte attrs). Result:
  - Wire 100: 12 things (ids 5785, 5799, 5805-5807, 8150-8152, 8155-8156,
    26897, 37234); payload ALWAYS 0x00.
  - Wire 150: 1 thing (id 37622); payload ALWAYS 0x00.
- Both are rare, always-zero 1-byte attributes. No wire values in 45-99 exist
  in the file (parse would have failed otherwise), so the only mapping risk
  for the >=1000 branch is wire >= 100.

### C++ patch (local, uncommitted, in otclient-src/) — the verified fix
1. `src/client/const.h`:
   - ThingAttr enum: added `ThingAttrWire150 = 150` (meaning TBD; payload 0
     on the one thing carrying it). `ThingAttrOpacity = 100` already existed.
   - ThingFlagAttr enum: added bits 53 (`ThingFlagAttrOpacity`) and 54
     (`ThingFlagAttrWire150`); bits 0-52 were already used.
2. `src/client/thingtype.cpp`:
   - `thingAttrToThingFlagAttr`: cases for Opacity and Wire150.
   - `unserialize` >=1000 mapping: `else if (attr > 16) attr -= 1;` ->
     `else if (attr > 16 && attr < 100) attr -= 1;` so wire >= 100 maps to
     itself (modern extended attributes are not part of the 10.10 shift).
   - `unserialize` switch: `case ThingAttrOpacity: m_opacityByte = fin->getU8();`
     and `case ThingAttrWire150: m_wire150 = fin->getU8();` — consume the byte,
     store raw, do not touch the float m_opacity (rendering unchanged).
3. `src/client/thingtype.h`: members `m_opacityByte{0}`, `m_wire150{0}` +
   getters `getOpacityByte()`, `getWire150()`.
4. `src/tools/datdump.cpp` (`thingTypeToJson`, items only): flags
   `opacity` / `wire150` (presence) + top-level `opacityByte` / `wire150`
   (raw value, or "none").
- Note: `serialize()` has a `default: break` for unknown attrs, so it does not
  break on the new attributes — it just does not round-trip them (pre-existing
  serialize limitations for modern versions; out of scope, the dump is read-only).

### Rebuild + rerun (same env as before, -j2)
- `cmake --build build -j2` -> 66/66, BUILD_EXIT=0 (04:36-04:46 UTC, ~9.5 min;
  the const.h change rebuilt most of the core; final LTO link again slow).
- Olympic dump: `cd workdir && LIBGL_ALWAYS_SOFTWARE=1 ALSOFT_DRIVERS=null
  timeout 180 xvfb-run -a <binary> --dump-dat-to-json=1041
  --dump-dat-output=olympic1041.json` -> EXIT=0, 04:47 UTC.
  Log: datdump1041b.log. **olympic1041.json = 77,451,492 bytes.**
- 8.60 control regression rerun: `--dump-dat-to-json=860
  --dump-dat-output=control860b.json` -> EXIT=0, 23,693,145 bytes
  (larger than the pre-patch 22,347,081 only because of the two new JSON
  fields). Counts identical to the pre-patch control (see below).
  Log: datdump860b.log.

### Validation (python3 json.load, workdir/olympic1041.json)
- Parses cleanly. Root keys: categories, clientVersion, contentRevision,
  datSignature. datSignature 0x467fd7e6 (matches .dat header),
  contentRevision 55270, clientVersion 1041.
- Categories (list lengths, all non-null): items 37,855; creatures 1,572;
  effects 165; missiles 86 — EXACTLY the Python exact-EOF parse counts
  (total 39,678). Item id range 100..37954.
- Ground items: 1,655; 1,598 carry int groundSpeed + int minimapColor.
  Sample: id 102 (speed 150, color 24), 103 (100, 129), 104 (160, 129),
  105 (150, 129), 106 (140, 129). (Item names are "" — the .dat carries no
  names; names come from items.otb / appearances.)
- Wire-100 (opacity) items in JSON: 12, ids match the Python scan exactly
  (5785, 5799, 5805, 5806, 5807, 8150, 8151, 8152, 8155, 8156, 26897, 37234),
  all opacityByte 0. Wire-150: 1 item (37622), value 0.
- 8.60 control (control860b.json): items 11,604, creatures 367, effects 70,
  missiles 42; 895 ground items; datSignature 0x4c28b721 — identical to the
  pre-patch control. NO REGRESSION.
