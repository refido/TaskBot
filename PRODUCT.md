# Product

<!-- impeccable:product-schema 1 -->

## Platform

desktop

The GUI is a native Windows desktop app (Rust, egui/eframe) in `gui/`. An
optional browser build stays open as a later step, as the
[GUI plan](docs/plans/2026-11-29-plan-gui.md) describes. It is not planned
work yet. A browser build would need its own approval, hosting decision and
accessibility proof.

## Users

The owner is the only user. They run TaskBot on their own Windows PC, the same
machine that runs the backend. They know the domain terms: operator, batch,
customer number, quota, Rekap Penjualan, run and queue. They use the GUI to set TaskBot
up, run and watch sales, and check results. Staff and other audiences are
not users.

## Product Purpose

TaskBot automates LPG customer sales in the shop's web app for several
operator accounts. Each operator has a daily allocation of 100 cylinders. The
GUI is the owner's way to operate TaskBot without a terminal. Everything the
CLI can do should become available in the API, and everything in the API
should become available in the GUI (DEC-061 widens this parity scope).

The GUI succeeds when the owner can do daily work from it without a
terminal:

- set up TaskBot on first run;
- manage operators and their logins;
- add customer batches;
- queue and cancel runs;
- read run results and reconciliation verdicts;
- recover from problems.

## Positioning

The GUI is a thin client over the local TaskBot API. It holds no business
rules of its own. The API decides, and the GUI shows the API's answer and
asks for confirmation before any write. It works only against a loopback
origin on the same PC, with a bearer token that can be saved in Windows
Credential Manager.

## Operating Context

- The owner starts the backend from the GUI's **Backend** panel or
  separately with `uv run --locked taskbot_serve.py`. The API listens on
  `http://127.0.0.1:8765` by default.
- Pages in sidebar order: Dashboard, Operators, Batches, Runs, Queue
  preview, Daily list, Customer search, Recovery, Deduplicate, Settings, Help
  and Setup.
- Feature switches (`TASKBOT_REKAP_*` and others) are off by default. The
  owner turns them on in stages, for example during the Rekap pilot.
- Development and testing use the standalone fixture
  (`taskbot-fixture`) with synthetic data only.

## Capabilities and Constraints

- **Language.** The GUI must offer both Indonesian and English, chosen in
  Settings. Today every label is English. Terms from the shop's web app, such
  as `Catat Penjualan` and `Rekap Penjualan`, stay exactly as the shop writes
  them in both languages.
- **Writes need confirmation.** Every write shows a review step first.
  Dismissing a confirmation sends nothing.
- **The owner starts real-shop actions.** A capture started from the GUI is
  an owner action. Agents never start one.
- **Private data stays hidden.** The GUI never shows logins, PINs, tokens or
  the shop address where a count or yes/no answer is enough. Customer numbers
  and names are masked unless the owner explicitly reveals them, on one page
  or for the session by turning privacy mode off.
- **Data clears on lock.** Lock, a rejected token and a change of origin
  clear the session's data and credentials from memory.
- **Distribution.** The GUI ships as a portable ZIP with a `manifest.json`
  that holds the SHA-256 and the source revision. Signing and MSIX are still
  open.
- **Still undecided.** Which Parity Q10 items (logging, debug and pause, log
  storage, bind/port/secrets, worker heartbeat) belong in the GUI.

## Brand Commitments

None recorded. The product name is TaskBot, and the desktop app is TaskBot
GUI.

## Evidence on Hand

- Owner docs: `docs/guides/gui-user-guide.md`,
  `docs/guides/gui-first-run.md`, `gui/README.md` and
  `gui/package/PORTABLE-README.md`.
- Fixture scenarios (populated, empty, db_down, large, the dedupe and batch
  recovery cases and more), listed in `gui/README.md`.
- No screenshots, testimonials or real customer data may be added. Use
  synthetic data only.

## Product Principles

1. **The API is the authority.** The GUI shows what the API returns and
   never guesses a state or invents a rule of its own.
2. **Make the safe choice the easy one.** Real sales and real money are
   involved, so writes need a review and a confirmation. When a result is
   ambiguous, show it as needing review, never as a success.
3. **Keep private data hidden.** Default to counts and masked values, and
   reveal details only on an explicit request.
4. **Give the terminal a replacement.** Each CLI task the owner still runs
   in a terminal is a GUI gap to close.
5. **Use the owner's words.** Use the domain terms the owner already uses,
   in the language they chose.

## Accessibility & Inclusion

The [GUI plan](docs/plans/2026-11-29-plan-gui.md) requires the following:

- full keyboard navigation with visible focus and a logical tab order;
- screen-reader names through AccessKit, tested with Windows Narrator;
- system, light and dark themes;
- correct layout under Windows display scaling.
