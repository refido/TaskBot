# GUI mascot v3 · 2026-12-17

**Objective.** The owner asked to put the approved v3 mascot without stars into
the GUI ("lalu implementasikan maskot v3 tanpa bintang ke GUI"). The source art
is `%USERPROFILE%\.taskbot\design\python-rust-v3\python-rust-v3-no-stars.png`,
SHA-256 `bc362bc1…b509ca`. This approval is K5, and this is step T3 of
the [mascot palette plan](../plans/2026-12-17-plan-gui-mascot-palette.md#10-tahap-implementasi-setelah-disetujui)
with the v3 art. The theme colours are unchanged (K1 to K4 are still open).

## Changes

- `gui/src/ui/brand.rs`: the 16×16 pixel robot is gone. The window icon is
  `mascot-256.png`, which eframe resizes for the Windows title bar and taskbar.
  The header mark keeps its 32-point slot and draws the bundled 32, 48 or 64 px
  PNG that matches the display scale.
- `gui/assets/mascot-{32,48,64,256}.png`: the exact art. Nothing is redrawn.
  The cream background that touches the border is made transparent with
  colour-decontaminated soft edges, so no ivory square or fringe shows on dark
  surfaces. The art is cropped to its bounding box and downsampled with a
  premultiplied Lanczos filter. The generator is
  `%USERPROFILE%\.taskbot\design\python-rust-v3\make_gui_assets.py`. It sits
  outside the repository, next to the source, and refuses any other source
  hash.
- `.gitignore`: four root-anchored exceptions publish only these PNGs.
- `gui/assets/taskbot.svg` stays because the
  [2026-12-12 dashboard note](2026-12-12-gui-dashboard.md) links to it. No code
  uses it.
- No new dependencies, and `Cargo.toml` and `Cargo.lock` are unchanged. The PNG
  decoder is `eframe::icon_data::from_png_bytes`, which eframe already ships on
  native targets.

## Evidence

| Check | Result |
| --- | --- |
| `cargo fmt --check` and `cargo clippy --all-targets --locked -- -D warnings` (default, `bench` and `fixture` features) | Pass |
| `cargo test --locked` | 345 passed, 5 ignored (as before), including 4 new `ui::brand` tests |
| Removing the `painter().image` call (mutation) | The header test fails on its single painted-mesh assertion |
| `cargo build --release --locked`, plus the `taskbot-fixture` binary | Pass |
| Signed-out window against the synthetic fixture (`populated`) at 150 % scale, light and dark, before and after | Title bar and header show the mascot. There is no light square on dark. The header mark uses the 48 px asset. |
| Pixel diff before and after | Changes appear in the title bar, the header mark and a 1 to 2 px sidebar or card shift. The same binary run twice moves by the same amount, so that shift is run-to-run noise. |

The screenshots and capture script are in
`%USERPROFILE%\.taskbot\design\python-rust-v3\gui-preview\`. They were not
committed. The capture redirected `APPDATA` and `LOCALAPPDATA`, used the
synthetic fixture only and drove only the Theme box through UI Automation.

## Open risks

- The three-headed art is busy at 16 to 32 px, as the design review noted.
  A simplified small-size icon would need new art and owner approval.
- The `.exe` file has no embedded icon resource, so Explorer shows the generic
  icon. That was already true and is outside this task.
