# Customer search in the desktop GUI

## F380 · VERIFIED · The integrated API preserves both parent test results

`129306e` integrates `6bd6521` and `1fbe140`. The merge keeps both route
contracts and both findings ranges, regenerates OpenAPI and the GUI projection,
and updates the remaining references to moved SQL files. The reviewed maintenance
SQL blob is identical to its source branch.

The serial default suite at `129306e` had 1,600 passes and 50 opt-in skips.
The JUnit comparison kept the exact union of 1,612 live-summary IDs and 1,639
DB-query IDs, with identical outcomes for every shared case. The fresh DB-query
parent run had 1,591 passes and 48 skips. The earlier live-summary parent run
used the identical runtime and test files at `acdab19`, with 1,567 passes and
45 skips. Ruff, mypy, Cargo format, all three Clippy configurations, Cargo
tests, release build and Markdown lint passed on the integrated revision.
[Integrated operator guide](../guides/operator-api-guide.md#search-customer-records-and-count-statuses)

Agent C ran the remaining gates on exactly `129306e` and reported 106 passing
opt-in PostgreSQL cases, passing `api_db_inside`, `api_direct`, and `api_crash`
harness cases, and a passing blocking external golden replay.

## F381 · VERIFIED · Search sends scoped numbers only in its JSON body

Customer search uses the API's two customer routes through the existing GUI
controller and cancellable transport. The search draft has a bounded, zeroized
number buffer. Requests share the buffer while in flight and send its entries in
the JSON body. The paste control exposes a count in AccessKit. Navigation and
Lock clear the draft and invalidate late results.
[Search controller](../../gui/src/controller/search.rs) · [GUI guide](../guides/gui-user-guide.md#customer-search)

## F382 · VERIFIED · Customer reveal is checked on request

Each search uses the current masking setting. A reveal request checks that the
settings version still matches the page and that masking remains off. Reveal
expires locally after ten seconds, and editing, refreshing, paging, hiding the
window, navigation and Lock clear it. Settings changes in another client are
observed on the next manual read or reveal check. The GUI uses no periodic
search or settings requests.
[Search tests](../../gui/src/features/search/tests.rs)

The GUI suite ran 73 passing tests with three ignored developer tools. Six
temporary changes each made their targeted test fail at runtime. Changing
POST to GET or adding a customer number to the query string failed the request
contract test. Bypassing masking or the settings version check failed the
reveal test. Keeping the search draft on navigation failed the clearing test.
Rendering raw numbers without reveal failed the AccessKit test. The original
source was restored after each change.

Cargo formatting, Clippy with default features, `bench`, and `fixture`, the
locked GUI test and release builds, and Markdown lint passed. The dashboard
data and startup paths did not change. The GUI benchmark was not rerun.

## Review follow-up

The paste buffer accepts up to 4,096 bytes of UTF-8, including separators, and
up to 100 numbers. Tests cover comma plus CRLF, spaces and tabs, and Unicode
whitespace. The boundary cases accept 4,096 bytes and reject 4,097 bytes or 101
numbers.

Each of the six changes that survived Agent C's earlier review now fails a
targeted test. The tests cover hiding an active reveal with the window,
rejecting reveal on stale results, the Both operators preset's Inside area,
the Recent preset just after midnight WIB, rejecting a page with the wrong
offset, and disabling reveal when every number in a page is masked. Restoring
the old buffer cap also fails the separator test.
