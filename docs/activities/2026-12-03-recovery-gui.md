# Read-only Recovery page

## F420 · VERIFIED · The desktop distinguishes incomplete recovery inventories

The Recovery page groups journal events by operator and shows interrupted runs
separately. It prints the unattributed-folder count when known. An empty,
busy, unreadable, missing, or wrong-account journal has a separate label. A
failed refresh suppresses the empty-state claim and labels any retained
inventory. The page reads manually and every 30 seconds while visible.
[Operator guide](../guides/operator-api-guide.md#review-an-interrupted-quota-event)

## F421 · VERIFIED · The event view reports evidence and confines reveal

The detail shows which local evidence is available. Receipt timestamps are
shown to the second in WIB. An absent start tells the operator to leave the
event open and review it with the owner. Only the operator's Rekap Penjualan
settles what happened. The four action labels are disabled.

The full number is read only when requested for the selected event. It is held
in zeroizing memory and expires after ten seconds. Lock, navigation, changing
the event, hiding the window, and manual hiding clear it. The tests check
masked AccessKit output and show the number with the fixture masking setting
enabled. The fixture's request history checks the GET methods and paths.
[GUI guide](../guides/gui-user-guide.md#recovery-review)

## F422 · VERIFIED · The combined API and GUI contracts passed fixture checks

Integration commit `3e06d32` combines the recovery API at `3b2c69c` with
`4e1fe60`. The merge includes the search, summary, and recovery routes.
OpenAPI regenerated with 25 routes. The GUI projection covers all three
recovery GET routes. The focused Python contract suite ran 63 passing tests
and 15 opt-in skips. No shared database or live installation was used.

Cargo formatting, all three Clippy configurations, 82 active locked Cargo
tests, and Markdown lint passed. Three Cargo developer checks remain ignored
by default. Each of seven temporary mutations failed its targeted test:
fetching before a reveal request, enabling the actions, treating an incomplete
inventory as empty, keeping a reveal through Lock, accepting a late reveal
after hiding the window, polling while hidden, and dropping receipt seconds.
The code was restored after each mutation.

```powershell
cargo fmt --manifest-path gui/Cargo.toml --check
cargo clippy --locked --manifest-path gui/Cargo.toml --all-targets -- -D warnings
cargo clippy --locked --manifest-path gui/Cargo.toml --all-targets --features bench -- -D warnings
cargo clippy --locked --manifest-path gui/Cargo.toml --all-targets --features fixture -- -D warnings
cargo test --locked --manifest-path gui/Cargo.toml
$env:PYTHON_DOTENV_DISABLED = '1'
uv run --locked python -m pytest -q tests/contract/test_recovery_review.py tests/contract/test_api_http.py
```

## F423 · VERIFIED · Review fixtures exercise incomplete scans and hostile data

The inventory test changes one empty-state requirement at a time. Mutations
S1 through S5 fail when the count, completeness, outstanding flag, directory
state, or operator state is ignored. S7 fails when the unavailable-count notice
is removed. S11 fails when an unknown state is labelled empty.

The hostile fixture supplies populated evidence marked unavailable, embeds a
synthetic full number in display text, and sends a malformed reveal. Mutations
S12, N12 and N10 fail when their corresponding guards are bypassed. Each
mutation failed at runtime and was restored individually.

The event and run buttons have distinct AccessKit names. After a failed
refresh, Show number explains that a successful refresh is required and
sends no reveal request.
