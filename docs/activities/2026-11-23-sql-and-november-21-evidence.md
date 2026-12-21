# Modernization SQL and November 21 evidence

Evidence moved verbatim from the [TaskBot modernization plan](../plans/2026-11-23-plan-modernization.md) on 2026-12-01. The plan keeps the design, phases and gates; this note keeps the recorded command output and measurements.

Read-only inspection in `D:\MyProject\TaskBot`. The prior turn’s preflight located `basic query.sql` and `deduplicate.sql`, counted one `run_meta.json` under `reports/2026/11/21`, confirmed the `.env.test` target is loopback, and checked the recorded branch and revision. Outputs below retain aggregate counts and code excerpts. Personal literals were excluded before displaying SQL. These commands did not execute SQL.

<details>
<summary>Inspection commands and selected output</summary>

## S01

```powershell
@'
from pathlib import Path
import re
for p in sorted(Path("db_query").rglob("*.sql")):
    print(p.name)
    s=p.read_text(encoding="utf-8-sig").splitlines()
    print("lines",len(s))
    for i,line in enumerate(s,1):
        z=line.strip()
        if not z.startswith("--"): continue
        z=re.sub(r"'[^']*'|\b\d{7,}\b|[\w.+-]+@[\w.-]+", "[omitted]",z)
        if re.search(r"SELECT|OPERATOR|KUOTA|DUPLI|DUPLIKA|TRX|TRANSA|CHECK|TODAY|LOWOKWARU|STEP|LANGKAH|MERGE|COUNT|ROLLBACK|BACKUP|REVIEW|CONFLICT|TIME|KONFLIK|LIST|REKAP|RINGKAS|AUDIT|CARI|CEK|PRIORI|STATUS|^--\s*\d+\.",z,re.I): print(i,z[:110])
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
basic query.sql
deduplicate.sql
lines 358
4 --OPERATOR 1 GET FOR TRX TODAY LOWOKWARU
```

## S02

```powershell
@'
from pathlib import Path
import re
allowed={"357305","Registered consumer NIK is invalid","Consumer not registered","Consumer is under 17","Consumer cannot transact at this base","Consumer data needs update","Max kuota reached","Sellable stock unavailable","month","day","public","OPERATOR_1","OPERATOR_2","operator_1","operator_2"}
for p in (Path("db_query/basic query.sql"),Path("db_query/deduplicate.sql")):
    print(p.name)
    raw=p.read_text(encoding="utf-8-sig")
    raw=re.sub(r"/\*[\s\S]*?\*/",lambda m:"\n"*m[0].count("\n"),raw)
    for n,line in enumerate(raw.splitlines(),1):
        z=line.split("--",1)[0].strip()
        if not z: continue
        z=re.sub(r"'(?:''|[^'])*'",lambda m:m[0] if m[0][1:-1] in allowed else "'[literal]'",z)
        z=re.sub(r"\b\d{7,}\b","[id]",z)
        z=re.sub(r"(?:\[id\]\s*,\s*){2,}","[id list], ",z)
        z=re.sub(r"(?:'\[literal\]'\s*,\s*){2,}","[literal list], ",z)
        if p.name.startswith("basic"):
            if re.fullmatch(r'"(?:UPDATED_TIME|LAST_TRANSACTION_TIME|PREVIOUS_TRANSACTION_TIME|KUOTA|MAX_KUOTA|NIK|NAMA_KONSUMER|STATUS_CODE_DESCRIPTION|STATUS_CODE)",?|\*',z) and n>53: continue
            print(n,z[:165])
        elif re.search(r"^\s*(SELECT|FROM|WHERE|DELETE|INSERT|CREATE|LOCK |BEGIN\b|COMMIT\b|ROLLBACK\b|HAVING|ORDER BY|ROW_NUMBER|CASE|RAISE|JOIN|WITH|AND |WHEN|INTO |UNION|EXCEPT|DO \$|SET |PARTITION|COUNT\(|AS (MATERIALIZED|\())",z,re.I):
            print(n,z[:145])
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
basic query.sql
16 FROM public."OPERATOR_1"
18 LEFT("NIK"::text, 6) = '357305'
26 AND "KUOTA" <= 5
51 "MAX_KUOTA" ASC NULLS LAST,
deduplicate.sql
165 LOCK TABLE
292 DELETE FROM public."OPERATOR_1" t
523 COMMIT;
```

## S03

```powershell
@'
from pathlib import Path
import re
p=Path(".env.test")
for i,line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(),1):
    if i not in (52,54,60,62): continue
    safe=re.sub(r"[A-Za-z0-9_]+",lambda m:m[0] if m[0].casefold() in {"area","region","lowokwaru","non","not","bukan","outside","selain","luar","dalam","untuk","kec","kecamatan","nik","only","kecuali","all","exclude","except","seluruh","no","semua"} else "[word]",line)
    print("test comment",i,safe[:100])
p=Path("db_query/basic query.sql")
for i,line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(),1):
    if i not in (103,108,122,158,161,162,164,165,169,171,173,236,259,273,310,313,321,322): continue
    line=re.sub(r"'[^']*'",lambda m:m[0] if re.fullmatch(r"'(?:\d{3}|357305)'",m[0]) else "'[label]'",line)
    line=re.sub(r"\b\d{7,}\b","[id]",line)
    print("basic",i,line.strip())
p=Path("db_query/deduplicate.sql")
for i,line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(),1):
    if i in (153,154,165,168,235,236,237,523,526): print("dedupe",i,re.sub(r"'[^']*'","'[message]'",line.strip()))

'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
test comment 52 # = LOWOKWARU [word] [word]
test comment 54 # != LOWOKWARU [word] [word]
test comment 60 # = LOWOKWARU [word] [word]
test comment 62 # != LOWOKWARU [word] [word]
basic 161 SELECT "UPDATED_TIME","LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME", * FROM public."OPERATOR_1" WHERE "STATUS_CODE" <> '422' AND ("STATUS_CODE" <> '409' OR "STATUS_CODE_DESCRIPTION" <> '[label]')
basic 164 SELECT "UPDATED_TIME","LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME", * FROM public."OPERATOR_1" WHERE "KUOTA" <= "MAX_KUOTA" AND "STATUS_CODE" <> '422'
basic 173 WHERE "KUOTA" > 1;
basic 273 LEFT("NIK"::text, 6) <> '357305'
dedupe 235 
```

## S04

```powershell
@'
from pathlib import Path
import json
for p in Path("reports/2026/11/21").glob("*/run_meta.json"):
    d=json.loads(p.read_text(encoding="utf-8-sig"))
    outs=(d.get("account_outcomes") or {}).values()
    for key in ("total","completed","error","failed_puzzle_solve"):
        print(key,sum((o.get("counts") or {}).get(key,0) for o in outs))
    cs=[o.get("counts") or {} for o in outs]
    print("all_skipped",sum(v for c in cs for k,v in c.items() if k.startswith("skipped_") and type(v) is int))
    print("other_keys_are_total",all(k in ("total","completed","error","failed_puzzle_solve") or k.startswith("skipped_") for c in cs for k in c))
    print("account_outcomes_fields_present",all("requested_nik_count" in o and "remaining_nik_count" in o for o in outs))
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
total 214
completed 200
all_skipped 14
other_keys_are_total True
error 0
failed_puzzle_solve 0
```

## S05

```powershell
rg -n '_SUCCESS_STATUSES|ReportStatusMapping\((409|422|429)|max_kuota|next_max_kuota|previous_transaction_time|^\s*(conflict|status_code|problem|nama_konsumer|jenis_pengguna)=|kuota_delta=' src/infrastructure/database/operator_store.py | Select-Object -First 53
```

```text
61:_SUCCESS_STATUSES = {"completed", "success", "successful"}
75:    "skipped_max_kuota": ReportStatusMapping(409, "Max kuota reached"),
76:    "skipped_out_of_stock": ReportStatusMapping(409, "Sellable stock unavailable"),
77:    "skipped_cannot_transact": ReportStatusMapping(409, "Unable to perform transaction"),
78:    "skipped_fraud": ReportStatusMapping(409, "NIK blocked due to suspected fraud"),
```

## S06

```powershell
rg -n 'OUT_OF_STOCK|out_of_stock|transaction_status|remaining_nik_count|return.*completed_with_errors' src/application/services/account_runner.py src/orchestration/transaction_processor.py | Select-Object -First 23
```

```text
src/orchestration/transaction_processor.py:100:                    event="transaction.out_of_stock",
src/orchestration/transaction_processor.py:266:                    self.reporter.skip_out_of_stock(
src/orchestration/transaction_processor.py:510:            "zero_stock": self.reporter.skip_out_of_stock,
src/application/services/account_runner.py:146:            (transactions["transaction_status"] or "completed")
src/application/services/account_runner.py:162:            transaction_status=transactions["transaction_status"],
```

## S07

```powershell
rg -n -i 'nik|url_application|dotenv|load_environment' src/infrastructure/config/settings.py src/infrastructure/config/environment.py | Select-Object -First 24
```

```text
src/infrastructure/config/environment.py:8:from dotenv.main import DotEnv
src/infrastructure/config/environment.py:10:DOTENV_PATH = Path(__file__).resolve().parents[3] / ".env"
src/infrastructure/config/environment.py:11:_NIK_KEY = re.compile(r"NIK(?:_\d+)?", re.IGNORECASE)
src/infrastructure/config/environment.py:15:def load_environment(
src/infrastructure/config/environment.py:19:    dotenv_path: Path | None = None,
```

## S08

```powershell
@'
from pathlib import Path
from collections import Counter
import json,re
rmap=json.loads(Path("nik_region_mapping.json").read_text(encoding="utf-8-sig"))
print("district_code_357305_named_lowokwaru",any(str(x.get("code"))=="357305" and str(x.get("name","")).strip().casefold()=="lowokwaru" for x in rmap.get("districts",[]) if isinstance(x,dict)))
s=Path("db_query/basic query.sql").read_text(encoding="utf-8-sig").splitlines()
def compact(part):
    return " ".join(re.sub(r"--.*","",line).strip() for line in part if re.sub(r"--.*","",line).strip())
left=compact(s[4:52]); right=compact(s[201:249])
print("primary_queries_identical_after_replacing_table", left.replace('"OPERATOR_1"','"OPERATOR_2"')==right)
print("selected_primary_filter_checks",all(x in left for x in ['"KUOTA" <= 5','NOT IN','THEN 0','THEN 1','THEN 3','ELSE 2','NULLS LAST']))
for n in (161,310):
    text=s[n-1]; print(n,"code_409_specific_description_is_quota", "'Max kuota reached'" in text,"other_string_lengths",[len(x) for x in re.findall(r"'([^']*)'",text) if x not in ('422','409','Max kuota reached')])
for n in (72,79): print("combined_filter_commented",n,s[n-1].lstrip().startswith("--"))
for rel in sorted(Path("db_query").rglob("*.sql")): print("file",rel.name)

'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
district_code_357305_named_lowokwaru False
primary_queries_identical_after_replacing_table True
161 code_409_specific_description_is_quota True other_string_lengths []
combined_filter_commented 72 True
combined_filter_commented 79 True
```

## S09

```powershell
rg -n '^(\s*(created_time|updated_time)=|\s*\{updated_time\}\s*=|\s*record\.event_time|\s*event_time =|\s*record\.last_transaction_time|\s*if record\.kuota_delta|\s*WHERE .*current_schema\(\)|\s*OPERATOR|\s*def _connect)' src/infrastructure/database/operator_store.py | Select-Object -Last 25
```

```text
20:OPERATOR_TABLE_NAMES = ("OPERATOR_1", "OPERATOR_2")
298:        event_time = _parse_report_datetime(
508:                            updated_time=sql.Identifier("UPDATED_TIME"),
782:        event_time = _normalize_datetime(record.event_time)
853:        if record.kuota_delta <= 0:
```

## S10

```powershell
rg -n '_parse_nik_list|environ\.get\(f"NIK|NIK_\{suffix\}|for nik in self.config.nik|load_environment\(dotenv_path\)' src/infrastructure/config/settings.py src/orchestration/transaction_processor.py
```

```text
[no stdout]
```

## S11

```powershell
@'
from pathlib import Path
import json,re
d=json.loads(Path("nik_region_mapping.json").read_text(encoding="utf-8-sig"))
print("root_keys",list(d))
for key,v in d.items():
    if not isinstance(v,(list,dict)): continue
    rows=v.values() if isinstance(v,dict) else v
    print("section",key,type(v).__name__,len(v))
    for row in rows:
        if not isinstance(row,dict): continue
        code=str(row.get("code",""))
        name=str(row.get("name",""))
        if re.sub(r"\D","",code)=="357305" or "lowokwaru" in name.casefold():
            print("matched_public_region",key,code,name)

'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
root_keys ['provinces', 'regencies', 'districts']
section districts list 7285
matched_public_region districts 35.73.05 Lowokwaru
```

## S12

```powershell
rg -n "replace\(|_index\(|district_code|districts.get|\[:6\]|\.join\(" nik_parser.py | Select-Object -First 30
```

```text
56:def _index(records: object, section: str) -> dict[str, str]:
91:        provinces=_index(payload.get("provinces"), "provinces"),
92:        regencies=_index(payload.get("regencies"), "regencies"),
93:        districts=_index(payload.get("districts"), "districts"),
107:    district_code = f"{nik[:2]}.{nik[2:4]}.{nik[4:6]}"
```

## S13

```powershell
rg -n 'return self\.status|^\s*"transaction_status"|remaining =|^\s*else "completed_with_errors"|transaction_error_count' src/application/models/transaction_outcome.py src/application/services/account_runner.py
```

```text
src/application/services/account_runner.py:162:            transaction_status=transactions["transaction_status"],
src/application/services/account_runner.py:184:        remaining = len(requested_niks - observed_niks)
src/application/services/account_runner.py:193:            "transaction_error_count": (
src/application/models/transaction_outcome.py:19:        return self.status == "completed" and bool(self.evidence.strip())
```

## S14

```powershell
@'
from pathlib import Path
import re
saved=Path("db_query/basic query.sql").read_text(encoding="utf-8-sig").splitlines()[4:52]
quoted="""SELECT "UPDATED_TIME", "LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME", "KUOTA", "MAX_KUOTA", "NIK", "NAMA_KONSUMER", "STATUS_CODE_DESCRIPTION", "STATUS_CODE", *
FROM public."OPERATOR_1" WHERE LEFT("NIK"::text, 6) = '357305'
AND "STATUS_CODE_DESCRIPTION" NOT IN ('Registered consumer NIK is invalid', 'Consumer not registered', 'Consumer is under 17', 'Consumer cannot transact at this base', 'Consumer data needs update')
AND "KUOTA" <= 5 ORDER BY CASE
WHEN "STATUS_CODE_DESCRIPTION" = 'Max kuota reached' AND "UPDATED_TIME" < DATE_TRUNC('month', CURRENT_DATE::timestamp) THEN 0
WHEN "STATUS_CODE_DESCRIPTION" = 'Sellable stock unavailable' AND "UPDATED_TIME"::date < CURRENT_DATE THEN 1
WHEN "STATUS_CODE_DESCRIPTION" IN ('Max kuota reached', 'Sellable stock unavailable') THEN 3 ELSE 2 END ASC,
"MAX_KUOTA" ASC NULLS LAST, "UPDATED_TIME" ASC;"""
def tokens(s):
    return re.findall(r"""'[^']*'|"[^"]*"|\w+|::|<=|<>|\S""",re.sub(r"--[^\n]*","",s))
print("posted_and_saved_tokens_equal", tokens(quoted)==tokens("\n".join(saved)))
print("main_files_reference_query_folder",any("db_query" in p.read_text(encoding="utf-8-sig").casefold() for p in [Path("main.py"),Path("user_sessions.py"),*Path("src").rglob("*.py"),*Path("scripts").rglob("*.py")]))

'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
posted_and_saved_tokens_equal True
main_files_reference_query_folder False
```

## S15

```powershell
@'
from pathlib import Path
from collections import Counter
import json
for f in Path("reports/2026/11/21").glob("*/run_meta.json"):
    d=json.loads(f.read_text(encoding="utf-8-sig")); outs=list(d.get("account_outcomes",{}).values())
    for s in ("completed","completed_with_errors","failed","running"):
        if d.get("status")==s: print("overall_status",s)
    for key in ("skipped_out_of_stock","error","failed_puzzle_solve"):
        print(key,sum((o.get("counts") or {}).get(key,0) for o in outs))
    print("operators_with_out_of_stock_row",sum(bool((o.get("counts") or {}).get("skipped_out_of_stock")) for o in outs))

'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
overall_status completed_with_errors
skipped_out_of_stock 2
operators_with_out_of_stock_row 2
```

## S16

```powershell
rg -n "^" src/application/services/account_runner.py | Select-String -Pattern "^(18[1-9]|19[0-9]):"
```

```text
181:            counts[row.status] = counts.get(row.status, 0) + 1
182:            observed_niks.add(str(row.nik))
183:        requested_niks = {str(nik) for nik in config.nik}
184:        remaining = len(requested_niks - observed_niks)
185:        counts["total"] = sum(counts.values())
```

## S17

```powershell
rg -n "^" src/infrastructure/database/operator_store.py | Select-String -Pattern "^(29[3-9]|30[0-9]|31[0-7]|80[7-9]|810|811|112[89]|113[0-6]|124[0-9]|125[0-3]):"
```

```text
293:    ) -> OperatorDbRecord:
294:        status = _normalize_status(payload.get("status"))
295:        is_successful = status in _SUCCESS_STATUSES
296:        status_mapping = _map_report_status(status)
297:        problem = "" if is_successful else _build_problem(payload)
```

## S18

```powershell
git status --short --branch --untracked-files=all
```

```text
## modernize
 M .gitignore
?? .env.test
?? docs/MODERNIZATION_PLAN.md
```

## S19

```powershell
@'
from pathlib import Path
import re
s=Path(".env.test").read_text(encoding="utf-8-sig")
for i,line in enumerate(s.splitlines(),1):
    m=re.match(r'^\s*(#\s*)?(NIK_[12])\s*=\s*(.*)$',line)
    if m:
        parts=m[3].strip().strip('"').strip("'").split(",")
        nums=[x.strip() for x in parts if re.fullmatch(r"\d{16}",x.strip())]
        print(i,m[2],"commented" if m[1] else "active","total",len(parts),"shape16",len(nums),"matching",sum(x[:6]=="357305" for x in nums),"other",sum(x[:6]!="357305" for x in nums))
def raw(key):
    m=re.search(r"(?m)^\s*"+key+r"\s*=([^\n#]*)",s)
    return m[1].strip().strip('"').strip("'") if m else ""
for key in ("DB_HOST","DB_PORT","DB_NAME","DB_USER","DB_PASSWORD"):
    v=raw(key)
    print(key,"present",bool(v),"looks_like_template",bool(re.fullmatch(r"(?:change[-_]?me|your[-_ ].+|example(?:[-_].*)?|dummy(?:[-_].*)?|<[^>]+>)",v,re.I)))
print("db_name_is_standard_maintenance_db",raw("DB_NAME").lower() in ("postgres","template0","template1"))

'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
53 NIK_1 active total 2 shape16 2 matching 0 other 2
55 NIK_1 commented total 2 shape16 2 matching 0 other 2
61 NIK_2 active total 2 shape16 2 matching 0 other 2
63 NIK_2 commented total 2 shape16 2 matching 0 other 2
DB_NAME present True looks_like_template False
db_name_is_standard_maintenance_db False
```

## S20

```powershell
rg -n "DOTENV_PATH|load_environment\(dotenv_path=|NIK_\{suffix\}|_parse_nik_list\(|for nik in self.config.nik" main.py src/infrastructure/config/environment.py src/infrastructure/config/settings.py src/orchestration/transaction_processor.py
```

```text
src/infrastructure/config/environment.py:10:DOTENV_PATH = Path(__file__).resolve().parents[3] / ".env"
src/infrastructure/config/environment.py:34:            dotenv_path=DOTENV_PATH if dotenv_path is None else dotenv_path,
src/infrastructure/config/settings.py:87:        single_nik = cls._parse_nik_list(environ.get("NIK", ""))
src/infrastructure/config/settings.py:118:            nik = cls._parse_nik_list(environ.get(f"NIK_{suffix}", ""))
src/infrastructure/config/settings.py:190:    def _parse_nik_list(raw_nik: str) -> tuple[str, ...]:
```

## S21

```powershell
Get-Content -Raw -Encoding UTF8 -LiteralPath docs/MODERNIZATION_PLAN.md
```

```text
# TaskBot modernization plan
```

## S22

```powershell
@'
from datetime import datetime
from pathlib import Path
from collections import Counter
import json,re
files=[p for p in Path("reports").glob("*/*/*/*/run_meta.json") if re.fullmatch(r"\d{8}_\d{6}_[a-f0-9]{4}",p.parent.name)]
target=[p for p in files if p.parent.name.startswith("20261121_")]
print("latest_date",max((p.parent.name[:8] for p in files),default=None),"summaries_on_day",len(target))
for p in target:
    d=json.loads(p.read_text(encoding="utf-8-sig"))
    a,b=map(datetime.fromisoformat,(d["started_at"],d["ended_at"]))
    print("start",a.isoformat(),"finish",b.isoformat(),"seconds",(b-a).total_seconds())
    print("overall", d["status"] if d["status"] in ("completed","completed_with_errors","failed","running") else "other")
    outs=list(d["account_outcomes"].values())
    for k in ("execution_status","persistence_status","transaction_status"):
        print(k,dict(Counter(v[k] if v[k] in ("completed","successful","completed_with_errors","failed") else "other" for v in outs)))
    for k in ("requested_nik_count","processed_nik_count","remaining_nik_count","transaction_error_count"):
        print(k,sum(v[k] for v in outs))
    for k in ("completed","skipped_out_of_stock","total"):
        print(k,sum(v["counts"].get(k,0) for v in outs))
    print("skipped",sum(n for v in outs for k,n in v["counts"].items() if k.startswith("skipped_")))
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
latest_date 20261121 summaries_on_day 1
start 2026-11-21T10:50:30+07:00 finish 2026-11-21T11:29:35+07:00 seconds 2345.0
overall completed_with_errors
execution_status {'completed': 2}
persistence_status {'successful': 2}
transaction_status {'completed_with_errors': 2}
requested_nik_count 1752
processed_nik_count 214
remaining_nik_count 1538
transaction_error_count 0
completed 200
skipped_out_of_stock 2
skipped 14
```

</details>

Graph cross-checks on `D-MyProject-TaskBot` found `_create_table_sql` at `src/infrastructure/database/operator_store.py:L965-L1005` and `ensure_tables_exist` as a caller. The queries used `index_status`, `search_graph`, an inbound `trace_path`, `get_code_snippet`, and `check_index_coverage`. The SQL folder is excluded from the index, the fixture is partially indexed, and the report folder has coverage gaps. The findings above use the files themselves or aggregate metadata reads.
