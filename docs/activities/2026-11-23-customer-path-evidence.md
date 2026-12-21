# Modernization customer path evidence

Evidence moved verbatim from the [TaskBot modernization plan](../plans/2026-11-23-plan-modernization.md) on 2026-12-01. The plan keeps the design, phases and gates; this note keeps the recorded command output and measurements.

Commands W01–W35 were run from the repository root. W36–W38 check the finished document and working tree. Expand the evidence to see the PowerShell commands and selected output. The tests use local test doubles. The historical counts use only saved files.

<details>
<summary>Commands, results and graph lookups for F42–F44</summary>

## W01

```powershell
Get-Content -LiteralPath AGENTS.md -Encoding UTF8
```

```text
**No claim without proof.**
```

## W02

```powershell
git status --short --branch --untracked-files=all
```

```text
## modernize
 M .gitignore
?? docs/MODERNIZATION_PLAN.md
```

## W03

```powershell
git rev-parse --short HEAD
```

```text
2e781dc
```

## W04

```powershell
rg -n '^## |^### |^#### |^\| [^|]+ \|' README.md | Select-String -Pattern '^([3-9][0-9]|1[0-9][0-9]):'
```

```text
76:## Complete workflow catalogue
86:### Happy flows
130:### Unhappy business flows
160:### Update failure flows
176:### Recoverable anomaly flows
```

## W05

```powershell
rg -n '^## Read this first|^### What a customer run does|^### What C7|^## 0\.|^\*\*F[0-9]+ —|^## Schema backup evidence' docs/MODERNIZATION_PLAN.md | Select-Object -First 30
```

```text
38:### What a customer run does
55:### What C7 and a fixture mean
```

## W06

```powershell
rg -n -i 'parametrize|^def test_.*(happy|flow|optional|nib|consent|choose|update|precheck|transaction)|^class .*Scenario' tests/unit/test_customer_workflow.py tests/contract/test_transaction_processor.py | Select-Object -First 105
```

```text
tests/unit/test_customer_workflow.py:429:def test_requested_happy_customer_path_matrix(
tests/unit/test_customer_workflow.py:443:def test_update_uses_parsed_region_and_birth_date_then_restarts_same_nik():
```

## W07

```powershell
rg -n '^(class|    def )|PrecheckAction\.|if .*PrecheckState\.' src/application/models/customer_workflow.py src/application/services/transaction_prechecks.py | Select-Object -First 108
```

```text
src/application/models/customer_workflow.py:10:class PrecheckAction(StrEnum):
src/application/services/transaction_prechecks.py:137:    def handle_pre_checks(
```

## W08

```powershell
rg -n '^NIK|^\s*(NIK|A|B) *(-|→)|^These|^The|^TaskBot' README.md | Select-String -Pattern '^([3-7][0-9]|8[0-9]|10[3-9]|12[0-9]|15[0-9]|17[0-9]):'
```

```text
64:NIK -> transaction -> puzzle
65:NIK -> customer type -> transaction -> puzzle
66:NIK -> consent -> transaction -> puzzle
67:NIK -> customer type -> consent -> transaction -> puzzle
68:NIK -> customer type -> consent -> update -> SAME NIK -> transaction -> puzzle
69:NIK -> consent -> update -> SAME NIK -> transaction -> puzzle
```

## W09

```powershell
rg -n --glob 'test_*.py' -i 'def test_.*(nib|happy_path|happy_flow|consent_only|update_only|state_sequence|precheck_sequence|direct_transaction)' tests
```

```text
tests\unit\test_customer_workflow.py:603:def test_nib_reminder_continues_once_then_resolves_transaction():
```

## W10

```powershell
@'
from pathlib import Path
import re
for file, spans in [
    ("tests/unit/test_customer_workflow.py",[(1,34),(108,198),(350,470),(595,627),(645,675)]),
    ("src/application/services/transaction_prechecks.py",[(137,173),(193,253),(340,382),(412,439)]),
    ("src/application/models/customer_workflow.py",[(10,38)]),
    ("src/orchestration/transaction_processor.py",[(175,191),(417,429)]),
]:
    print(file)
    body=Path(file).read_text(encoding="utf-8-sig").splitlines()
    for a,b in spans:
        for i in range(a,b+1):
            s=body[i-1]
            if file.endswith("test_customer_workflow.py") and a in (350,595,645) and i<355: continue
            s=re.sub(r"\d{8,}|[\w.+-]+@[\w.-]+","[fixture]",s)
            print(f"{i}: {s}")
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
389:             1,
436:     assert action is expected_action
354:                 return PrecheckAction.RESTART_AFTER_UPDATE
419:             if not outcome.success_confirmed:
```

## W11

```powershell
git ls-files -- "*conftest.py" "pytest.ini" ".env.test"
```

```text
pytest.ini
```

## W12

```powershell
rg -n -F 'nib_reminder' tests | Select-String -Pattern 'consent|choose_type|customer_type|TRANSACTION_READY|UPDATE_REQUIRED' | Select-Object -First 24
```

```text
tests\unit\test_customer_type_modal.py:241:@pytest.mark.parametrize("next_state", ["transaction_ready", "consent",
```

## W13

```powershell
rg -n -i 'def test_.*(state|flow|update|nib)|parametrize' tests/integration/test_entrypoints.py tests/unit/test_precheck_observation.py | Select-Object -First 25
```

```text
tests/unit/test_precheck_observation.py:137:def test_single_state_resolution(case, state):
```

## W14

```powershell
@'
from pathlib import Path
for name, spans in [
    ("README.md", [(61,63),(77,88),(104,107),(180,193)]),
    ("src/application/services/transaction_prechecks.py", [(139,173),(182,258)]),
    ("src/orchestration/transaction_processor.py", [(95,105),(190,206),(401,405)]),
    ("src/application/models/transaction_outcome.py", [(9,25)]),
    ("tests/unit/test_customer_workflow.py", [(42,106),(627,643),(655,676)]),
    ("tests/contract/test_transaction_processor.py", [(1403,1418),(1464,1490)]),
    ("docs/MODERNIZATION_PLAN.md", [(1,40),(48,56),(298,311)]),
    ("pytest.ini", [(1,20)])]:
    rows = Path(name).read_text(encoding="utf-8-sig").splitlines()
    print(name)
    for a,b in spans:
        for i in range(a,min(b,len(rows))+1):
            line = rows[i-1]
            print(f"{i}: {line[:270].encode('ascii','backslashreplace').decode()}")
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
61: All of these paths are valid before the normal transaction and puzzle stages:
104: The application may insert consent or the NIB reminder between other optional
199:                     continue
19:         return self.status == "completed" and bool(self.evidence.strip())
```

## W15

```powershell
@'
from pathlib import Path
import re
for name, spans in [
    ("tests/unit/test_customer_workflow.py", [(35,42),(470,595)]),
    ("src/application/services/transaction_prechecks.py", [(384,414),(440,455)]),
    ("tests/contract/test_transaction_processor.py", [(1403,1481)]),
    ("tests/integration/test_transaction_confirmation.py", [(26,39)]),
    ("docs/MODERNIZATION_PLAN.md", [(5,5)]),
]:
    rows = Path(name).read_text(encoding="utf-8-sig").splitlines()
    print(name)
    for a,b in spans:
        for i in range(a,min(b,len(rows))+1):
            print(f"{i}: " + re.sub(r"\d{12,}", "[fixture]", rows[i-1]).encode("ascii","backslashreplace").decode())
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
1458:     assert reporter.started == ["[fixture]"]
1459:     assert prechecks.allow_flags == [True, False]
1460:     assert len(reporter.complete_calls) == 1
1461:     assert reporter.retry_calls == []
```

## W16

```powershell
@'
import os, sys
from pathlib import Path
def read_only(event, args):
    if event == "open":
        path, _, flags = args
        if isinstance(path, (bytes, str)) and Path(os.fsdecode(path)).name.lower() == ".env":
            raise PermissionError("dotenv read blocked")
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("file write blocked")
    if event in {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.system",
                 "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo"}:
        raise PermissionError(event)
sys.addaudithook(read_only)
sys.path.insert(0, str(Path.cwd()))
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
from itertools import permutations
from runpy import run_path
from unittest.mock import Mock
fakes = run_path("tests/unit/test_customer_workflow.py")
actions = fakes["PrecheckAction"]
def check(prefix, update):
    service, parts = fakes["build_live_service"]()
    service.parse_nik = Mock(return_value=Mock())
    dash = service.dashboard
    tail = ("request", "form", "confirm", "saved") if update else ()
    expected = prefix + tail
    pending = list(expected) + ["ready"]
    seen = []
    def display():
        state = pending[0]
        dash.entry = {"type": "customer_type", "ready": "transaction_ready"}.get(state, "unknown")
        dash.modal = "nib_reminder" if state == "nib" else None
        for component, label in zip(parts, ("consent", "form", "request", "confirm", "saved"), strict=True):
            component.visible_now = state == label
    def step(label):
        def advance():
            assert pending.pop(0) == label
            seen.append(label)
            display()
        return advance
    dash.on_customer_type = step("type")
    dash.on_nib_reminder = step("nib")
    for component, label in zip(parts, ("consent", "form", "request", "confirm", "saved"), strict=True):
        component.on_action = step(label)
    display()
    result = service.handle_pre_checks("example-customer", "fixture")
    assert result is (actions.RESTART_AFTER_UPDATE if update else actions.CONTINUE)
    assert tuple(seen) == expected and not service.reporter.skips
    assert dash.home_calls == int(update)
    return result.value
for update in (False, True):
    results = [check(p, update) for size in range(4) for p in permutations(("type", "consent", "nib"), size)]
    print(f"{len(results)} fake screen orders passed -> {results[0]}")

'@ | .\.venv\Scripts\python.exe -I -B -
```

```text
16 fake screen orders passed -> continue
AssertionError
```

## W17

```powershell
@'
from pathlib import Path
rows = Path("README.md").read_text(encoding="utf-8").splitlines()
for start, end in [(64,69),(93,102),(139,149),(167,174),(183,193)]:
    marker = "NIK -> " if start == 64 else "| "
    count = sum(row.startswith(marker) for row in rows[start-1:end])
    print(f"README.md:{start}-{end} = {count}")
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
README.md:64-69 = 6
README.md:93-102 = 10
README.md:139-149 = 11
README.md:167-174 = 8
README.md:183-193 = 11
```

## W18

```powershell
@'
from pathlib import Path
lines = Path("src/application/services/transaction_prechecks.py").read_text(encoding="utf-8").splitlines()
for i, line in enumerate(lines, 1):
    if 257 <= i <= 345 or 'parse_nik' in line or 'customer_data' in line:
        print(f"{i}: {line}")
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
267:                     customer = customer_update_data_from_nik(self.parse_nik(nik))
269:                     return self._skip_nik_parsing_failure(nik, started_at, exc)
```

## W19

```powershell
rg -n -A 30 'def customer_update_data_from_nik' src
```

```text
src\application\models\customer_workflow.py-72-        nik=result.original_nik,
src\application\models\customer_workflow.py-73-        city=result.kota_kabupaten,
```

## W20

```powershell
@'
import os, sys
from pathlib import Path
def read_only(event, args):
    if event == "open":
        path, _, flags = args
        if isinstance(path, (bytes, str)) and Path(os.fsdecode(path)).name.lower() == ".env":
            raise PermissionError("dotenv read blocked")
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("file write blocked")
    if event in {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.system",
                 "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo"}:
        raise PermissionError(event)
sys.addaudithook(read_only)
sys.path.insert(0, str(Path.cwd()))
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
import pytest
case = "tests/unit/test_customer_workflow.py::"
names = (
    "test_requested_happy_customer_path_matrix",
    "test_update_uses_parsed_region_and_birth_date_then_restarts_same_nik",
    "test_nib_reminder_continues_once_then_resolves_transaction",
    "test_nib_close_records_skip_and_resets_without_closing_other_modal",
)
raise SystemExit(pytest.main(["-q", "-s", "--noconftest", "-p", "no:cacheprovider", *[case + name for name in names]]))
'@ | .\.venv\Scripts\python.exe -I -B -
```

```text
INTERNALERROR> PermissionError: file write blocked
```

## W21

```powershell
@'
import os, sys
from pathlib import Path
def read_only(event, args):
    if event == "open":
        path, _, flags = args
        if isinstance(path, (bytes, str)) and Path(os.fsdecode(path)).name.lower() == ".env":
            raise PermissionError("dotenv read blocked")
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("file write blocked")
    if event in {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.system",
                 "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo"}:
        raise PermissionError(event)
sys.addaudithook(read_only)
sys.path.insert(0, str(Path.cwd()))
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
from itertools import permutations
from runpy import run_path
from unittest.mock import Mock
fakes = run_path("tests/unit/test_customer_workflow.py")
actions = fakes["PrecheckAction"]
def check(prefix, update):
    service, parts = fakes["build_live_service"]()
    service.parse_nik = Mock(return_value=Mock())
    dash = service.dashboard
    tail = ("request", "form", "confirm", "saved") if update else ()
    expected = prefix + tail
    pending = list(expected) + ["ready"]
    seen = []
    def display():
        state = pending[0]
        dash.entry = {"type": "customer_type", "ready": "transaction_ready"}.get(state, "unknown")
        dash.modal = "nib_reminder" if state == "nib" else None
        for component, label in zip(parts, ("consent", "form", "request", "confirm", "saved"), strict=True):
            component.visible_now = state == label
    def step(label):
        def advance():
            assert pending.pop(0) == label
            seen.append(label)
            display()
        return advance
    dash.on_customer_type = step("type")
    dash.on_nib_reminder = step("nib")
    for component, label in zip(parts, ("consent", "form", "request", "confirm", "saved"), strict=True):
        component.on_action = step(label)
    display()
    result = service.handle_pre_checks("example-customer", "fixture")
    if result is not (actions.RESTART_AFTER_UPDATE if update else actions.CONTINUE):
        print("unexpected outcome", prefix, update, result.value, "observed", seen, "events", [e[1]["event"] for e in service.reporter.events])
    assert result is (actions.RESTART_AFTER_UPDATE if update else actions.CONTINUE)
    assert tuple(seen) == expected and not service.reporter.skips
    assert dash.home_calls == int(update)
    return result.value
for update in (False, True):
    results = [check(p, update) for size in range(4) for p in permutations(("type", "consent", "nib"), size)]
    print(f"{len(results)} fake screen orders passed -> {results[0]}")

'@ | .\.venv\Scripts\python.exe -I -B -
```

```text
16 fake screen orders passed -> continue
unexpected outcome () True skip observed ['request'] events ['customer_update_required', 'customer_update_form_opened', 'nik_parsing_failed']
AssertionError
```

## W22

```powershell
@'
import os, sys
from pathlib import Path
def read_only(event, args):
    if event == "open":
        path, _, flags = args
        if isinstance(path, (bytes, str)) and Path(os.fsdecode(path)).name.lower() == ".env":
            raise PermissionError("dotenv read blocked")
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("file write blocked")
    if event in {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.system",
                 "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo"}:
        raise PermissionError(event)
sys.addaudithook(read_only)
sys.path.insert(0, str(Path.cwd()))
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
import pytest
case = "tests/unit/test_customer_workflow.py::"
names = (
    "test_requested_happy_customer_path_matrix",
    "test_update_uses_parsed_region_and_birth_date_then_restarts_same_nik",
    "test_nib_reminder_continues_once_then_resolves_transaction",
    "test_nib_close_records_skip_and_resets_without_closing_other_modal",
)
raise SystemExit(pytest.main(["-q", "-s", "--noconftest", "-p", "no:cacheprovider", "-p", "no:logging", *[case + name for name in names]]))
'@ | .\.venv\Scripts\python.exe -I -B -
```

```text
.........
9 passed in 0.33s
```

## W23

```powershell
rg -n -B 2 -A 30 '^class CustomerUpdateData|^def customer_update_data_from_nik' src/application/models/customer_workflow.py
```

```text
50-
```

## W24

```powershell
@'
import os, sys
from pathlib import Path
def read_only(event, args):
    if event == "open":
        path, _, flags = args
        if isinstance(path, (bytes, str)) and Path(os.fsdecode(path)).name.lower() == ".env":
            raise PermissionError("dotenv read blocked")
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("file write blocked")
    if event in {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.system",
                 "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo"}:
        raise PermissionError(event)
sys.addaudithook(read_only)
sys.path.insert(0, str(Path.cwd()))
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
from itertools import permutations
from runpy import run_path
from datetime import date
from types import SimpleNamespace
fakes = run_path("tests/unit/test_customer_workflow.py")
actions = fakes["PrecheckAction"]
def check(prefix, update):
    service, parts = fakes["build_live_service"]()
    sample = "0" * 16
    service.parse_nik = lambda _: SimpleNamespace(original_nik=sample, kota_kabupaten="Test City", birth_date=date(2000, 1, 1))
    dash = service.dashboard
    tail = ("request", "form", "confirm", "saved") if update else ()
    expected = prefix + tail
    pending = list(expected) + ["ready"]
    seen = []
    def display():
        state = pending[0]
        dash.entry = {"type": "customer_type", "ready": "transaction_ready"}.get(state, "unknown")
        dash.modal = "nib_reminder" if state == "nib" else None
        for component, label in zip(parts, ("consent", "form", "request", "confirm", "saved"), strict=True):
            component.visible_now = state == label
    def step(label):
        def advance():
            assert pending.pop(0) == label
            seen.append(label)
            display()
        return advance
    dash.on_customer_type = step("type")
    dash.on_nib_reminder = step("nib")
    for component, label in zip(parts, ("consent", "form", "request", "confirm", "saved"), strict=True):
        component.on_action = step(label)
    display()
    result = service.handle_pre_checks(sample, "fixture")
    assert result is (actions.RESTART_AFTER_UPDATE if update else actions.CONTINUE)
    assert tuple(seen) == expected and not service.reporter.skips
    assert dash.home_calls == int(update)
    return result.value
for update in (False, True):
    results = [check(p, update) for size in range(4) for p in permutations(("type", "consent", "nib"), size)]
    print(f"{len(results)} fake screen orders passed -> {results[0]}")

'@ | .\.venv\Scripts\python.exe -I -B -
```

```text
16 fake screen orders passed -> continue
16 fake screen orders passed -> restart_after_update
```

## W25

```powershell
@'
import os, sys
from pathlib import Path
def read_only(event, args):
    if event == "open":
        path, _, flags = args
        if isinstance(path, (bytes, str)) and Path(os.fsdecode(path)).name.lower() == ".env":
            raise PermissionError("dotenv read blocked")
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            raise PermissionError("file write blocked")
    if event in {"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.system",
                 "subprocess.Popen", "socket.connect", "socket.bind", "socket.getaddrinfo"}:
        raise PermissionError(event)
sys.addaudithook(read_only)
sys.path.insert(0, str(Path.cwd()))
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
import pytest
case = "tests/contract/test_transaction_processor.py::"
names = ("test_successful_update_restarts_same_nik_without_consuming_retry_budgets",)
raise SystemExit(pytest.main(["-q", "-s", "--noconftest", "-p", "no:cacheprovider", "-p", "no:logging", *[case + name for name in names]]))
'@ | .\.venv\Scripts\python.exe -I -B -
```

```text
1 passed in 2.40s
```

## W26

```powershell
rg -n -m 6 '20261121|2026-11-21|workflow_events|workflow\.json' docs/MODERNIZATION_PLAN.md | ForEach-Object { $_.Substring(0, [Math]::Min(440, $_.Length)) }
```

```text
2969:latest_date 20261121 summaries_on_day 1
2970:start 2026-11-21T10:50:30+07:00 finish 2026-11-21T11:29:35+07:00 seconds 2345.0
```

## W27

```powershell
rg -n 'def record_workflow_event|workflow_events|workflow\.json|workflow\.csv' src/reporting src/infrastructure | Select-Object -First 22
```

```text
rg: src/reporting: The system cannot find the file specified. (os error 2)
```

## W28

```powershell
@'
from pathlib import Path
rows=Path("docs/MODERNIZATION_PLAN.md").read_text(encoding="utf-8").splitlines()
for i in [197,198,199,200,201,202,2944,2945,2946,2947,2948,2949,2950,2968,2969,2970,2971,2972,2973]:
    print(f"{i}: {rows[i-1][:340].encode('ascii','backslashreplace').decode()}")
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
2969: latest_date 20261121 summaries_on_day 1
2971: overall completed_with_errors
```

## W29

```powershell
rg -n 'def record_workflow_event|workflow_events|def _record_workflow_event' src/web/reporter.py src/orchestration/transaction_processor.py src/application/services/transaction_prechecks.py
```

```text
src/web/reporter.py:599:        self.workflow_events.append(workflow_event)
src/web/reporter.py:600:        self._append_jsonl(self.workflow_events_path, asdict(workflow_event))
```

## W30

```powershell
@'
from pathlib import Path
from collections import Counter
import json
from itertools import chain
runs = [m.parent for m in Path("reports").glob("*/*/*/20261121_*/run_meta.json")]
print("Nov 21 saved runs", len(runs))
known = {"customer_type_selected", "consent_continued", "customer_nib_reminder_continued", "customer_update_success", "same_nik_restart_after_update"}
for name in ("workflow_events.jsonl", "items.jsonl"):
    files = sorted(chain.from_iterable(run.rglob(name) for run in runs))
    tally, total, keys = Counter(), 0, set()
    for file in files:
        with file.open(encoding="utf-8-sig") as stream:
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                total += 1
                keys.update(row)
                value = row.get("event") if name.startswith("workflow") else str(row.get("status","")).split("_", 1)[0]
                if value in known or value in {"completed", "skipped", "failed", "error"}:
                    tally[value] += 1
                else:
                    tally["other"] += 1
    print(name, "files", len(files), "rows", total, "fields", sorted(k for k in keys if k in {"nik","event","status","operator_id"}), "counts", dict(sorted(tally.items())))
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
Nov 21 saved runs 1
workflow_events.jsonl files 2 rows 398 fields ['event', 'nik', 'operator_id'] counts {'consent_continued': 169, 'customer_nib_reminder_continued': 2, 'customer_type_selected': 28, 'other': 199}
items.jsonl files 2 rows 214 fields ['nik', 'operator_id', 'status'] counts {'completed': 200, 'skipped': 14}
```

## W31

```powershell
@'
from pathlib import Path
import json
from collections import Counter, defaultdict
runs = [m.parent for m in Path("reports").glob("*/*/*/20261121_*/run_meta.json")]
tags = {"customer_type_selected":"type", "consent_continued":"consent", "customer_nib_reminder_continued":"NIB", "customer_update_success":"updated", "same_nik_restart_after_update":"same NIK"}
detect = {"customer_type_detected", "consent_detected", "customer_nib_reminder_detected"}
def rows(path):
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)
actions, outcomes = defaultdict(list), defaultdict(list)
unclassified = missing_key = 0
for run in runs:
    for items in sorted(run.rglob("items.jsonl")):
        for kind, path in [("item", items), ("event", items.with_name("workflow_events.jsonl"))]:
            for row in rows(path):
                if not row.get("nik") or not row.get("operator_id"):
                    missing_key += 1
                    continue
                k = (items.parent, row["operator_id"], str(row["nik"]))
                if kind == "item":
                    outcomes[k].append(row.get("status",""))
                elif row.get("event") in tags:
                    actions[k].append(tags[row["event"]])
                elif row.get("event") not in detect:
                    unclassified += 1
print("absent keys", missing_key, "unclassified events", unclassified, "duplicate terminal keys", sum(len(v)>1 for v in outcomes.values()), "action keys without item", len(actions.keys()-outcomes.keys()))
for status in ["completed","skipped"]:
    counts = Counter(tuple(actions.get(k, [])) for k,v in outcomes.items() if len(v)==1 and v[0].split("_",1)[0]==status)
    print(status, "action patterns", len(counts), "items", sum(counts.values()))
    for path, n in sorted(counts.items()):
        print("  ", ">".join(path) if path else "(no logged optional action)", n)
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
absent keys 0 unclassified events 0 duplicate terminal keys 0 action keys without item 0
completed action patterns 6 items 200
   (no logged optional action) 26
   NIB 1
   consent 146
   consent>NIB 1
   type 14
   type>consent 12
skipped action patterns 3 items 14
   (no logged optional action) 2
   consent 10
   type 2
```

## W32

```powershell
@'
from pathlib import Path
for meta in sorted(Path("reports").glob("*/*/*/20261121_*/run_meta.json")):
    for p in [meta, *sorted(meta.parent.rglob("workflow_events.jsonl")), *sorted(meta.parent.rglob("items.jsonl"))]:
        print(p.as_posix())
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
reports/2026/11/21/20261121_105030_7a95/run_meta.json
reports/2026/11/21/20261121_105030_7a95/operators/operator_01/workflow_events.jsonl
reports/2026/11/21/20261121_105030_7a95/operators/operator_02/workflow_events.jsonl
reports/2026/11/21/20261121_105030_7a95/operators/operator_01/items.jsonl
reports/2026/11/21/20261121_105030_7a95/operators/operator_02/items.jsonl
```

## W33

```powershell
Get-Content -LiteralPath docs/MODERNIZATION_PLAN.md -Encoding UTF8 -Tail 12
```

```text
**B14**
```

## W34

```powershell
rg -n -A 15 '^    def record_workflow_event' src/web/reporter.py
```

```text
587-        """Append one business milestone without creating a terminal row."""
592-            nik=display_nik(nik),
```

## W35

```powershell
rg -n '^### Phase 1 acceptance procedure|^## Appendix|^\*\*F4[0-9] |^### Recover' docs/MODERNIZATION_PLAN.md README.md | ForEach-Object { $_.Substring(0, [Math]::Min(110, $_.Length)) }
```

```text
README.md:176:### Recoverable anomaly flows
docs/MODERNIZATION_PLAN.md:89:**F40 — VERIFIED as a historical report.** The latest standard run-summary date 
docs/MODERNIZATION_PLAN.md:280:**F41 — VERIFIED differences between the backup and a freshly created table.** 
docs/MODERNIZATION_PLAN.md:356:### Phase 1 acceptance procedure
docs/MODERNIZATION_PLAN.md:409:## Appendix. Command evidence
```

W16 and W21 exposed an invalid value in the one-off fake update record. W23 shows the field checks. W24 supplies explicit dummy fields and repeats the whole check. W20 stopped before test collection when pytest's logging plugin tried to open a file for writing. W22 disables that plugin and runs the selected tests. W27 searched one missing directory. W29 located the reporter in `src/web/reporter.py`.

## W36

```powershell
@'
from pathlib import Path
import re
doc = Path("docs/MODERNIZATION_PLAN.md").read_text(encoding="utf-8-sig")
part = doc.split("\n### How many customer paths are there?\n", 1)[1].split("\n### What C7 and a fixture mean\n", 1)[0]
routes = re.findall(r"^\| (\d+)\. ", part, re.M)
assert routes == [str(n) for n in range(1,11)]
for n in (42,43,44):
    assert part.count(f"**F{n} ") == 1
data = re.findall(r"^\| ([^|]+?) \| (\d+) \| (\d+) \|$", part, re.M)
assert len(data) == 6
assert (sum(int(r[1]) for r in data), sum(int(r[2]) for r in data)) == (200,14)
assert doc.count("\n## Customer path evidence\n") == 1
assert "16 fake screen orders passed -> restart_after_update" in doc
assert "9 passed in 0.33s" in doc and "1 passed in 2.40s" in doc
assert "[How many customer paths are there?](../plans/2026-11-23-plan-modernization.md#how-many-customer-paths-are-there)" in doc
print("10 numbered rows; 6 saved patterns; totals 200 and 14; evidence and section links present")
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
10 numbered rows; 6 saved patterns; totals 200 and 14; evidence and section links present
```

## W37

```powershell
git diff --stat
```

```text
 .gitignore | 6 +++++-
 1 file changed, 5 insertions(+), 1 deletion(-)
```

W02 and W38 both list the existing `.gitignore` edit and the untracked plan. The ordinary Git diff statistic covers tracked files.

## W38

```powershell
git status --short --branch --untracked-files=all
```

```text
## modernize
 M .gitignore
?? docs/MODERNIZATION_PLAN.md
```

**Readback on November 23.** W01, W36, W37 and W38 were repeated. The focused reads below locate the saved findings and the original claims.

## W39

```powershell
rg -n -A 31 '^\*\*W36\*\*' docs/MODERNIZATION_PLAN.md
```

```text
4066:**W36**
```

## W40

```powershell
rg -n '^### How many customer paths|^\*\*F4[234] |^## Customer path evidence|^\| C[1-7] |^####? Phase 1' docs/MODERNIZATION_PLAN.md
```

```text
57:### How many customer paths are there?
3272:## Customer path evidence
```

## W41

```powershell
rg -n -m 12 '^\| .*C[1-7]\b|^## 0\.|^## 5\.|^## Appendix\.|^### What C7' docs/MODERNIZATION_PLAN.md | ForEach-Object { $_.Substring(0, [Math]::Min(510, $_.Length)) }
```

```text
164:## 0. Owner’s claims
427:## 5. Risks and owner questions
451:## Appendix. Command evidence
```

**Graph lookups.** The index reported changed metadata on source files and excludes the saved reports. The findings use direct source reads and the report aggregates above.

```text
index_status({"project":"D-MyProject-TaskBot"})
"status":"ready"
```

```text
search_graph({"project":"D-MyProject-TaskBot","file_pattern":"transaction_prechecks.py","name_pattern":"^(handle.*|run.*|_handle.*(nib|update)|resolve.*)$","limit":25})
  handle_pre_checks Method 137-382 5 33
```

```text
search_graph({"project":"D-MyProject-TaskBot","file_pattern":"test_customer_workflow.py","name_pattern":"^test_.*(flow|happy|optional|nib|consent|choose|update|transaction).*$","limit":40})
  test_requested_happy_customer_path_matrix Function 429-440 0 3
```

```text
trace_path({"project":"D-MyProject-TaskBot","function_name":"D-MyProject-TaskBot.src.application.services.transaction_prechecks.TransactionPrechecksService.handle_pre_checks","direction":"inbound","depth":1,"limit":20})
  _handle_pre_checks 1
```

```text
get_code_snippet({"project":"D-MyProject-TaskBot","qualified_name":"D-MyProject-TaskBot.tests.unit.test_customer_workflow.test_requested_happy_customer_path_matrix"})
"start_line":429,"end_line":440
```

```text
check_index_coverage({"project":"D-MyProject-TaskBot","paths":["README.md","AGENTS.md","docs/MODERNIZATION_PLAN.md","src/application/services/transaction_prechecks.py","src/application/models/customer_workflow.py","src/application/models/transaction_outcome.py","src/orchestration/transaction_processor.py","tests/unit/test_customer_workflow.py","tests/contract/test_transaction_processor.py","tests/integration/test_transaction_confirmation.py","pytest.ini"],"scopes":["src/application","tests"],"scope_limit":100})
"freshness":"metadata_changed"
```

```text
check_index_coverage({"project":"D-MyProject-TaskBot","paths":["reports/2026/11/21/20261121_105030_7a95/run_meta.json","reports/2026/11/21/20261121_105030_7a95/operators/operator_01/workflow_events.jsonl","reports/2026/11/21/20261121_105030_7a95/operators/operator_02/workflow_events.jsonl","reports/2026/11/21/20261121_105030_7a95/operators/operator_01/items.jsonl","reports/2026/11/21/20261121_105030_7a95/operators/operator_02/items.jsonl","src/web/reporter.py"],"scopes":["reports"],"scope_limit":10})
"status":"excluded"
```

</details>
