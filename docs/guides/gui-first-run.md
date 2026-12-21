# First-run setup in the desktop GUI

**Status 2026-12-06.** Implemented in parity package P7 (gap G14) and
registered by parity integration wave 1. **Setup** is the last navigation
entry in the desktop app, after **Help**.

## Guided setup checklist

A new owner can configure TaskBot in the desktop app instead of running
`scripts/import_env_settings.py`. The **Setup** page is a checklist over the
screens that already exist. It changes nothing itself: each step has a button
that opens the screen where the change is made, with that screen's own review
and confirmation.

| Step | Done when | Button opens |
| --- | --- | --- |
| 1. Set the shop address and run settings | The shop address is a real `http` or `https` address, not the `https://your-app.example` placeholder from migration 004 (any `.example` host counts as a placeholder) | Settings |
| 2. Add an active operator | At least one operator is active | Operators |
| 3. Save each active operator's login | At least one operator is active and every active operator has a saved login | Operators |
| 4. Add a customer batch | At least one batch has been added, in any state (finished or expired batches count too). **Optional** when the database queue is on, because database runs select customers without a batch | Batches |

The page shows how many steps are done and names the next one. If the API
cannot be read, the page shows "No data available" and the shell's problem
status, and marks no step done. When every
step is done or optional, it says setup is complete and offers **Open Runs**.

### What the page reads

The checklist uses three existing reads and no new API route:
`GET /v1/settings`, `GET /v1/operators` and `GET /v1/batches?limit=1`. It
keeps only counts and yes/no values. It never shows a login, a PIN, a customer
number or the shop address itself. Inactive operators are counted separately
and do not complete steps 2 or 3.

### What stays in the terminal

Copying an existing `.env` file stays a terminal command run by the owner:

```powershell
uv run --locked python scripts/import_env_settings.py [PATH] [--include-customer-lists]
```

An API endpoint that imports a `.env` in one transaction is not built. It
needs separate owner approval (Parity Q12).
