# Android port — module contract (v1)

Three components, three owners, one contract. Nobody edits another owner's
files. Paths are relative to the repo root (`C:/thermetery-boardview`).

| Component | Files | Role |
|---|---|---|
| Python export | `board_export.py` | BoardModel → JSON for the renderer |
| JS renderer | `android/app/src/main/assets/viewer.html`, `viewer.js`, `viewer.css` | canvas rendering + touch UI |
| Android shell | everything else under `android/` (Gradle, Kotlin, manifest) | file open, key dialog, Python embed, WebView host |

Native kernels are already built at `android/app/src/main/jniLibs/<abi>/lib*.so`
(arm64-v8a + x86_64, 16 KB-aligned, NDK r29; see `build_android_native.bat`).

---

## 1. Board JSON schema (the wire format)

All coordinates are board-world units, **y-up** (the renderer flips). Net and
layer references are integer indices into the `nets` / `layers` arrays; `-1`
means unknown/none.

### `open_board` result

```jsonc
{
  "ok": true,
  "version": 1,
  "meta": {
    "title": "Gigabyte_X570_GAMING_X_REV1.01",   // display name (file stem)
    "format": "tvw",          // tvw | tvw-compal | fz | xzzpcb | gencad | brd | asc
    "warnings": ["..."],      // BoardModel.warnings if present, else []
    "units_per_mm": null,     // float when known, else null
    "bbox": [minx, miny, maxx, maxy],   // overall board bounds from pins+outlines
    "traces_available": true  // BoardModel.topology_available
  },
  "layers": ["TOP", "BOTTOM"],   // render layers known so far (indices stable)
  "nets": ["GND", "+3V3", "..."],
  "components": [
    {
      "ref": "U1",
      "x": 0.0, "y": 0.0,          // component origin (Component.x/y)
      "layer": 0,                   // index into layers (TOP=0, BOTTOM=1 always)
      "rotation": 0.0,              // degrees, as stored
      "bbox": [minx, miny, maxx, maxy],   // absolute, transform baked in
      "outline": [[x, y], ...],     // absolute polygon, or null (use bbox)
      "device": "10K",              // optional: Component.device (value /
                                    // part); key omitted when empty
      "shape": "R0402",             // optional: Component.shape (footprint
                                    // name); key omitted when empty
      "props": {"description": "...", "part_number": "..."},  // optional BOM
                                    // metadata (FZ); absent when none
      "pins": [
        {"name": "1", "x": 1.23, "y": 4.56, "net": 17}   // ABSOLUTE coords
      ]
    }
  ]
}
```

**Pin coordinates are absolute** — the exporter bakes in the component
position/rotation/mirror transform exactly the way `viewer.py` does for
hit-testing (study `viewer.py`'s component/pin transform before writing it;
the shape's pins are relative offsets in `Shape.pins`).

### Failure result (any function)

```jsonc
{"ok": false, "error": "key_required", "reason": "missing",  "format": "fz"}
{"ok": false, "error": "key_required", "reason": "invalid",  "format": "xzzpcb"}
{"ok": false, "error": "parse_error",  "reason": "<message>", "format": "?"}
```

`key_required` maps from `fz_parser.FZKeyError.reason` and the XZZ
`model.key_required` convention — see `viewer.py:_load_with_key_prompt` for
the existing retry semantics the Kotlin shell replicates.

### `load_traces` result

```jsonc
{
  "ok": true,
  "layers": ["TOP", "BOTTOM", "In1", "..."],  // REPLACES the layer list (superset)
  "segments": {                // flat parallel arrays, one entry per segment
    "x1": [], "y1": [], "x2": [], "y2": [],
    "layer": [],               // index into layers above
    "net": [],                 // index into nets from open_board, -1 unknown
    "width": []                // world units; 0 = hairline
  },
  "vias": { "x": [], "y": [], "net": [] }     // may be empty arrays
}
```

Synthetic ratsnest topologies (GENCAD/BRD/FZ/XZZ) export their airwires as
segments too — mark them with `"synthetic": true` at the top level so the
renderer draws them dashed.

---

## 2. Python module: `board_export.py`

Module-level functions (called from Kotlin via Chaquopy; module keeps the
current board in a module-global):

```python
def open_board(path: str, key: str | None = None) -> str:   # JSON per §1
def load_traces() -> str:                                    # JSON per §1
def ping() -> str:    # '{"ok": true, "native": {"tvw": true, "xzz": true, "rc6": true}}'
def validate_key(fmt: str, key_text: str) -> str  # "ok" | human-readable problem;
                                                  # shared with the desktop key
                                                  # manager via src/key_store.py
```

- Returns JSON **strings** (never dicts) — one `json.dumps`, compact separators.
- Never raises across the bridge: catch everything, return the failure shape.
- `open_board` must NOT build topology (keep first paint fast);
  `load_traces` triggers the build (TVW: seconds — the shell calls it off
  the UI thread).
- `ping()` reports whether each native kernel loaded — the shell logs it at
  startup (it proves the jniLibs + bare-soname loader path works on-device).

## 3. JS global: `window.bv` (renderer exposes)

```js
bv.onBoard(json)    // string or object; replaces current board, fits view
bv.onTraces(json)   // attaches segments/vias, replaces layer list
bv.onStatus(text)   // status line ("Parsing…", "Building topology…", "")
bv.onError(text)    // toast/banner, auto-dismiss
bv.onRecent(json)   // string or object: the Open recent list (§6a), sent in
                    // answer to Android.listRecent() and after every change
```

## 4. Kotlin bridge: `window.Android` (shell injects via addJavascriptInterface)

```js
Android.openFilePicker()   // SAF picker; shell parses; later calls bv.onBoard(...)
Android.openFolderPicker() // SAF tree picker for folder-shaped boards
                           // (eM-Test .asc sets); shell copies the *.asc
                           // members to cache and parses the directory
Android.loadTraces()       // async; shell later calls bv.onTraces(...)
Android.openKeyManager()   // launches KeyManagerActivity (per-format key screen)
Android.log(msg)           // logcat passthrough (tag "BoardviewJS")
Android.appInfo()          // SYNC, returns a JSON string for the About page:
                           // {"version","build","platform","os"} (iOS bakes
                           // it in at document start)
Android.openUrl(url)       // open in the system browser; the shells only
                           // accept https URLs under the project repo
Android.openLicenses()     // native third-party licenses screen
Android.listRecent()       // async; shell answers with bv.onRecent(...)
Android.openRecent(id)     // reopen a recent entry without the system picker;
                           // same parse / remembered-key flow as a pick
Android.removeRecent(id)   // forget one entry; shell re-sends bv.onRecent
Android.clearRecent()      // "Clear recent"; shell re-sends bv.onRecent
```

The four recent methods are fire-and-forget on both shells (iOS script
messages cannot return values). The renderer shows its recent UI only when
`listRecent` and `openRecent` exist, so the dev harness and older shells
never show it.

**Renderer dev-harness rule:** when `window.Android` is undefined (desktop
browser), the renderer must show its own file input + drag-drop that loads a
board JSON file directly, and auto-fetch `./sample.json` if present. This is
how the renderer is developed and tested without Android.

## 5. Renderer v1 feature scope

- Pan (one-finger drag / mouse drag), pinch zoom (+ wheel zoom on desktop),
  double-tap to zoom in, "fit" button. Maintain zoom-to-focal-point math.
- Tap: select component (nearest within dp-scaled radius; prefer pins when
  zoomed in). At a TOP or BOTTOM view the tap resolves to parts/pins on
  the visible layer first and falls back to ghosted other-layer parts only
  when nothing on the visible layer is hit (ALL / inner-layer views take
  any layer). Selection shows an info panel: ref, pin count, and pin→net
  list; tapping a pin/net name highlights that net (all pins on it + its
  segments in bright color, everything else dimmed).
- Layer cycle button (TOP/BOTTOM/inner when present): components on other
  layers ghosted; segments filtered to layer, selected net always shown on
  all layers.
- View rotation: two toolbar buttons rotate the view in 90-degree steps
  (state threaded through fit/hit-test/rasterize).
- View mirror, matching the desktop viewer: the BOTTOM layer (index 1) is
  shown mirrored about the board's x extent ("as if the board were flipped
  over"); a `Mirror` toolbar button (`#bv-btn-mirror`) toggles a user
  mirror that is XORed with the BOTTOM auto-mirror
  (`mirrored = (layerIdx === 1) ^ userMirror`), so Mirror at BOTTOM shows
  it un-mirrored and Mirror at ALL/TOP shows them mirrored. The mirror is
  applied in world space before the view rotation. The button's `.on`
  state reflects the effective mirror; toggling mirror or cycling the layer
  keeps the world point under the viewport centre in place (a drag in
  progress continues from the new position). Centring on a part/pin and
  "Fit" account for the view rotation, so the target lands on the intended
  screen point at any rotation. `board_export` bakes no mirror into
  coordinates. User mirror resets on each new board. The Mirror button sits
  between Fit and the rotate buttons so it is visible without scrolling
  the strip on a 375 px-wide phone. Later buttons (Measure, Keys, About)
  go after the rotate buttons so Open…Mirror keep fitting 375 px
  (Mirror's right edge is at 361 px of a 367 px strip; there is no
  room left before it).
- Selection panel tabs: canvas pin tap → Net tab (net highlighted); body
  tap → Pins tab. Tapping a Net-tab row jumps to that member (centred on
  the pin, row marked selected) and stays on the Net tab with the same net
  highlight; the Pins tab is updated silently.
- Traces toggle button: first press calls `Android.loadTraces()` (or loads
  from the dev-harness JSON if it already has segments).
- Search box with prefix autocomplete over refdes and nets (datalist is fine).
- Render perf: pre-render static layers to offscreen canvas(es) at current
  zoom bucket; composite + transform during gestures; re-rasterize on gesture
  end. Must stay interactive with 50k segments + 20k pins (typical desktop
  board), on a phone.
- Colors: dark background, Thermetery-ish palette; selected net bright
  yellow/cyan; synthetic ratsnest dashed.

## 6. Android shell v1 feature scope

- Single activity, fullscreen WebView (assets served from
  `file:///android_asset/viewer.html` or WebViewAssetLoader — either is fine,
  JS needs no network). `addJavascriptInterface(bridge, "Android")`.
- SAF `ACTION_OPEN_DOCUMENT` + two manifest `ACTION_VIEW` intent filters so
  the app is offered as "open with" for
  `.tvw/.fz/.pcb/.cad/.brd/.brd2/.bv/.asc`: (1) a `pathPattern` filter
  (`file`/`content`, `*/*`) for URIs that carry the file name in their
  path, and (2) a `content` + `application/octet-stream` filter with no
  host/pathPattern for opaque-id documents (Downloads root `msf:<id>`,
  Drive, browser/messenger downloads), which no pathPattern can match.
  Filter 1 needs the intent to carry a type (inferred from the provider
  for `content://`; a `file://` sender must set one). Filter 2 covers the
  extensions Android has no MIME mapping for (typed
  `application/octet-stream`); `.asc` has a `MimeTypeMap` mapping, so it
  is not typed octet-stream and an opaque-id `.asc` is not offered (moot — a lone `.asc` only shows the
  folder hint), and a sender-supplied type such as `application/zip` is
  not matched. Since filter 2 fires for any opaque-id binary document,
  `handleIncomingUri` gates on the trimmed `DISPLAY_NAME` extension — a
  1–5 character alphanumeric suffix containing a letter (unsupported
  extension → error toast, nothing copied; no extension, including dotted
  names like `rev1.0` → parser content-sniffs) — refuses documents over
  512 MiB (`SIZE`, plus a bounded copy), and does the name/size query, the
  gate and the copy on the worker thread, never the UI thread. A user who
  picks Boardview with "Always" for an unrelated binary must clear the
  default in app settings (documented in `android/README.md`). Copy the
  content stream to `cacheDir/boards/<displayName>` — **keep it for the whole
  session** (lazy topology re-reads the path later; do not delete after parse).
- Python startup in `Application.onCreate` on a background thread
  (`Python.start`), parse calls on a single background executor (Python is
  effectively single-threaded under the GIL).
- On `key_required`: native dialog with multi-line input, message naming the
  format (ASUS .fz = 44 hex words / XZZ .pcb = 16 hex digits), retry up to 3
  times (mirror `viewer.py:_load_with_key_prompt`), optional "remember on this
  device" → `filesDir/keys/<fmt>.txt`; pass remembered key automatically on
  next `open_board` failure of that format. `android:allowBackup="false"`.
- Chaquopy: Python 3.13, `pip { install "numpy==1.26.2" }`, abiFilters
  arm64-v8a + x86_64. Python sources staged by a Gradle copy task
  (`:app:stagePythonSources`) from the repo root, **preserving the
  `src/` package paths** (the parser core uses relative imports and
  cannot be flattened). The authoritative module list lives in
  `android/app/build.gradle.kts` (`pythonRootModules` +
  `pythonPackageModules`): `board_export.py` at the staged root plus
  the `src/` package (`__init__.py, ratsnest.py, runtime_paths.py,
  key_store.py, units.py, tvw_compal.py, tvw_topology.py`) and
  `src/parsers/` (`__init__.py, boardview.py, gencad_parser.py,
  brd_parser.py, allegro_parser.py, asc_parser.py, tvw_parser.py,
  tvw_master_fp.py, tvw_trace_scanners.py, fz_parser.py, xzzpcb_parser.py,
  tvw_native.py, xzz_native.py`). The Gradle task fails the build if a
  listed file is missing — when a module moves or a new import is
  added to the core, update the list in the same change. (NEVER glob
  the repo root — it contains gitignored sample boards and Windows
  DLLs.)
- minSdk 24, targetSdk 35, versionName from repo git describe if easy, else
  hardcode `0.1.0`.
- Local toolchain: JDK 17 (`JAVA_HOME`), Gradle 8.10 invoked directly with
  `-p android` (no wrapper), an Android SDK located via `sdk.dir` in the
  gitignored `android/local.properties` (falling back to `ANDROID_HOME`
  when that file is absent), and a CPython 3.13 for
  Chaquopy's `buildPython` — Chaquopy 17 requires buildPython's minor
  version to match the target (3.13); the older anaconda 3.11 does not
  work. `app/build.gradle.kts` resolves it from `CHAQUOPY_BUILD_PYTHON`,
  else `py -3.13` on Windows, else `python3.13`; nothing machine-specific
  is hardcoded. Full instructions: `android/README.md`.

## 6a. Open recent (both shells)

Desktop parity with `viewer.py`'s File ▸ Open recent / startup launcher.

- **What is recorded:** every board that *parsed successfully* — picker
  file, picker folder (eM-Test `.asc` set) and "Open with" (Android
  `ACTION_VIEW`, iOS document hand-off) — at most 10, most recent first.
  Duplicates collapse: same entry id (a reopen), same source URI / path,
  or same kind + display name + byte size (the same file reached through
  two providers). Failed or cancelled opens are not recorded.
- **`bv.onRecent` payload:**
  `{"items":[{"id","name","kind":"file"|"folder","format","openedAt","available"}]}`
  — `format` is `open_board`'s `meta.format`, `openedAt` is epoch
  milliseconds, `available` is the shell's best guess that the source can
  still be read (the renderer greys out unavailable rows, like the desktop's
  missing entries).
- **Persistence, Android (`RecentStore.kt`):** prefer a persisted SAF read
  grant (`takePersistableUriPermission`) on the original document/tree URI —
  always available for picker results; fall back to an app-private copy in
  `filesDir/recent/<id>/` when the grant is not persistable (typical for
  `ACTION_VIEW`). Copies are capped at 256 MiB in total (oldest copy-backed
  entries are evicted). Grants are released when their entry is evicted,
  removed or cleared. The list is `filesDir/recent.json`.
- **Persistence, iOS (`RecentStore.swift`):** prefer a security-scoped
  bookmark (the file picker opens in place, `asCopy: false`; folders were
  already in place); fall back to an app-private copy under Application
  Support/recent/<id>/ for Inbox hand-offs. Same caps. The list is
  Application Support/recent.json; list and copies are excluded from backup.
- **Reopen:** the shell stages the source into `cacheDir/boards/` exactly like
  a pick and runs the normal parse flow, so remembered decryption keys apply
  (`rememberedKeyFormat` from the display name, then the `key_required`
  retry).
- **Failure:** when the source is gone, unreadable or its grant was revoked,
  the shell shows a toast (`bv.onError`) and a native "Board unavailable —
  Remove it from Recent?" dialog (Remove / Keep). Parse errors of a still
  readable file are reported as usual and keep the entry.
- **UI:** the empty screen lists recent boards (with Clear recent); while a
  board is open the list is behind the toolbar's **Recent** button
  (`#bv-btn-recent`, after Measure — never before Mirror, see §5). Each
  row: name, format, last opened; ✕ removes the row. Clear recent needs a
  second tap within 3 s.
- **Copy names:** every app-private copy (session copy in `boards/`, recent
  copy) is named by `safeFileName`: path/reserved characters → `_`, and an
  empty, `.` or `..` name → `board`, so a hostile provider's display name
  can never escape the target directory.

## 7. What v1 explicitly does NOT include

Measurement tool, walker/diagnostics, .fz decrypted-text cache (disabled on
Android — native RC6 makes it unnecessary), Play Store packaging, x86 32-bit.

eM-Test Expert `.asc` sets (directory-shaped boards) ARE supported, via
the dedicated folder flow: the "Folder" toolbar button calls
`Android.openFolderPicker()` (SAF `ACTION_OPEN_DOCUMENT_TREE`); the
shell copies the tree's `*.asc` members (size/count-capped) to
`cacheDir/boards/<folderName>/` and parses the cached directory — the
dispatcher routes directory paths to the ASC parser. Picking a *single*
`.asc` file (picker or "open with") shows a hint dialog that routes to
the folder picker, since a single-document grant cannot read the
sibling members.
