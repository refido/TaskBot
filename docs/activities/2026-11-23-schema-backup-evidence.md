# Modernization schema backup evidence

Evidence moved verbatim from the [TaskBot modernization plan](../plans/2026-11-23-plan-modernization.md) on 2026-12-01. The plan keeps the design, phases and gates; this note keeps the recorded command output and measurements.

The owner supplied `db_query/schema backup.sql` as the schema reference. SHA-256: `CA994610E28BFE0DCDAFBF80470B452D11501A18A76D9370280387EA5B8D6D89` (B04). The comparison reads file text and imports only Python standard-library modules. It never executes dump statements or connects to PostgreSQL. The graph coverage check marked the SQL backup `excluded`, so findings use direct inspection.

<details>
<summary>Read-only commands and output excerpts</summary>

## B01

```powershell
Get-Content -LiteralPath AGENTS.md -Encoding UTF8
```

```text
No claim without proof. Never connect to a real/production database. Only a local test DB.
```

## B02

```powershell
Get-ChildItem -LiteralPath db_query -File | Sort-Object Name | Select-Object Name,Length
```

```text
Name              Length
----              ------
basic query.sql    31813
deduplicate.sql    12566
schema backup.sql   3223
```

## B03

```powershell
git status --short --branch --untracked-files=all
```

```text
## modernize
 M .gitignore
?? docs/MODERNIZATION_PLAN.md
```

## B04

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath 'db_query/schema backup.sql' | Select-Object -ExpandProperty Hash
```

```text
CA994610E28BFE0DCDAFBF80470B452D11501A18A76D9370280387EA5B8D6D89
```

## B05

```powershell
rg -n '^\*\*F3[789]|^\*\*Live check|^\*\*Evidence boundary|^\*\*Later decisions|^\*\*Change and verification boundary|^\| \*\*DB dictionary|^  - \[SQL|^## SQL and November|^### SQL guide|^#### What an operator|^\*\*PARTIAL inventory|^\| \*\*Dummy-input guide|^\*\*What the owner|^\| \*\*C4 /' docs/MODERNIZATION_PLAN.md
```

```text
279:**Live check.** The fixture specifies a loopback host. It does not establish that the named database contains only local test data; its password field also looks like a template (S19). No connection was opened. To verify the dictionary, identify the dedicated local test database or supply a schema-only export. For a confirmed test copy, restrict SQL to `SELECT` from `information_schema` / `pg_catalog` for server version, tables, column order, types, defaults, primary keys, indexes and triggers. A comparison of those metadata fields needs no customer rows or credentials in this document. The repository’s own DB initialization/import commands can write and are outside this inspection.
375:| **DB dictionary** | F39 lists all 14 source-declared fields and how the writer uses them. | On a confirmed local test copy, save a dated, schema-only SELECT comparison. Document unexpected tables, defaults, keys, indexes or triggers. Recheck after the schema or a migration changes. |
262:**F39 — VERIFIED in the source definition; live schema UNVERIFIED.** Think of one operator table as a card file with one current record per customer number. The SQL notebook explicitly names `public."OPERATOR_1"` and `public."OPERATOR_2"`. The Python writer constructs quoted `OPERATOR_<suffix>` names and inspects `current_schema()` during migration. A source declaration establishes the intended layout. The installed live schema, indexes, constraints, triggers and actual row contents require a separate check. Evidence: `src/infrastructure/database/operator_store.py:L194,L972-L986,L1012-L1016,L1096-L1111,L1186-L1206`.
```

## B06

```powershell
rg -n -i -o '^-- Dumped (from database|by pg_dump) version [0-9.]+|^\s*(?:CREATE\s+(?:UNIQUE\s+)?(?:TABLE|SCHEMA|INDEX|VIEW|SEQUENCE|FUNCTION|TRIGGER|EXTENSION)|ALTER\s+(?:TABLE|SCHEMA|SEQUENCE)|ADD CONSTRAINT|COPY |INSERT INTO|GRANT |REVOKE |BEGIN;|COMMIT;)' -- 'db_query/schema backup.sql' | Select-Object -First 120
```

```text
7:-- Dumped from database version 18.4
8:-- Dumped by pg_dump version 18.4
33:CREATE TABLE
51:ALTER TABLE
58:CREATE TABLE
76:ALTER TABLE
83:ALTER TABLE
84:    ADD CONSTRAINT
```

## B07

```powershell
rg -n -o 'CREATE TABLE public\."OPERATOR_[0-9]+"|ALTER TABLE ONLY public\."OPERATOR_[0-9]+"|ADD CONSTRAINT "[A-Za-z_0-9]+" PRIMARY KEY \("[A-Z_]+"\)|^\s*"[A-Z_]+" (?:bigint|integer|text|boolean|timestamp without time zone)(?: DEFAULT (?:\x27\x27::text|0|false|CURRENT_TIMESTAMP))?(?: NOT NULL)?' -- 'db_query/schema backup.sql'
```

```text
[no stdout]
```

## B08

```powershell
rg -n '^_COLUMN_NAMES|^    "[A-Z_]+",|CREATE TABLE IF NOT EXISTS|\{[a-z_]+\} (?:TEXT|BIGINT|INTEGER|BOOLEAN|TIMESTAMP)' src/infrastructure/database/operator_store.py | Select-Object -First 51
```

```text
972:            CREATE TABLE IF NOT EXISTS {table} (
974:                {nik} BIGINT PRIMARY KEY,
984:                {previous_transaction_time} TIMESTAMP WITHOUT TIME ZONE,
```

## B09

```powershell
rg -n -i 'live schema|live test.schema|test copy|dedicated local test database|fixture specifies|source.declared|backup contents|two files under|two files actually|schema.only export|deployed version' docs/MODERNIZATION_PLAN.md | Select-Object -First 32
```

```text
235:**F37 — VERIFIED from the two files actually under `db_query`.** They are an operator’s query notebook and a separate duplicate-cleanup script. The previous count of four SQL files covered multiple directories including `backup`. There are **two** files under `db_query` itself (directory inventory, S01 and S08). The files were read as text. No statement from either file was submitted to a database.
262:**F39 — VERIFIED in the source definition; live schema UNVERIFIED.** Think of one operator table as a card file with one current record per customer number. The SQL notebook explicitly names `public."OPERATOR_1"` and `public."OPERATOR_2"`. The Python writer constructs quoted `OPERATOR_<suffix>` names and inspects `current_schema()` during migration. A source declaration establishes the intended layout. The installed live schema, indexes, constraints, triggers and actual row contents require a separate check. Evidence: `src/infrastructure/database/operator_store.py:L194,L972-L986,L1012-L1016,L1096-L1111,L1186-L1206`.
375:| **DB dictionary** | F39 lists all 14 source-declared fields and how the writer uses them. | On a confirmed local test copy, save a dated, schema-only SELECT comparison. Document unexpected tables, defaults, keys, indexes or triggers. Recheck after the schema or a migration changes. |
```

## B10

```powershell
@'
from pathlib import Path
import re
lines=Path("db_query/schema backup.sql").read_text(encoding="utf-8-sig").splitlines()
inside=False
print("line_count",len(lines))
for i,line in enumerate(lines,1):
    s=line.strip()
    if s.startswith("-- Dumped ") and " version " in s: print(i,s)
    if re.match(r"^CREATE TABLE ",s,re.I):
        inside=True
        print(i," ".join(re.findall(r"CREATE TABLE|public|OPERATOR_\d+",s,re.I)))
        continue
    if inside:
        if s.startswith(");"):
            inside=False; continue
        clean=re.sub(r"'[^']+'","'[literal]'",s)
        print(i,clean)
    elif re.match(r"^(ALTER TABLE ONLY |ADD CONSTRAINT )",s,re.I):
        print(i," ".join(re.findall(r"ALTER TABLE ONLY|ADD CONSTRAINT|PRIMARY KEY|public|OPERATOR_\d+(?:_pkey)?|NIK",s,re.I)))
patterns={"separate_indexes":r"CREATE\s+(?:UNIQUE\s+)?INDEX\b","foreign_keys":r"FOREIGN\s+KEY\b|\bREFERENCES\s+","triggers":r"CREATE\s+(?:CONSTRAINT\s+)?TRIGGER\b","data_statements":r"^\s*(?:COPY\b|INSERT\s+INTO\b)","table_owner_clauses":r"\bOWNER\s+TO\b"}
body="\n".join(l for l in lines if not l.lstrip().startswith(("--","\\")))
for label,pat in patterns.items(): print(label,len(re.findall(pat,body,re.I|re.M)))
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
line_count 103
7 -- Dumped from database version 18.4
33 CREATE TABLE public OPERATOR_1
58 CREATE TABLE public OPERATOR_2
34 "NIK" bigint NOT NULL,
46 "PREVIOUS_TRANSACTION_TIME" timestamp without time zone,
84 ADD CONSTRAINT OPERATOR_1_pkey PRIMARY KEY NIK
separate_indexes 0
foreign_keys 0
triggers 0
data_statements 0
table_owner_clauses 2
```

## B11

```powershell
@'
from pathlib import Path
import re
sql=Path("db_query/schema backup.sql").read_text(encoding="utf-8-sig")
py=Path("src/infrastructure/database/operator_store.py").read_text(encoding="utf-8-sig")
def fields(block, pattern):
    result={}
    for line in block.strip().splitlines():
        name,clause=re.fullmatch(pattern,line.strip().rstrip(",")).groups()
        name=name.upper()
        clause=re.sub(r'CONSTRAINT "[^"]+"\s*','',clause,flags=re.I).upper()
        t=re.match(r"TIMESTAMP WITHOUT TIME ZONE|BIGINT|INTEGER|TEXT|BOOLEAN",clause)[0]
        default=re.search(r"\bDEFAULT (''(?:::TEXT)?|0|FALSE|CURRENT_TIMESTAMP)\b|\bDEFAULT ('')",clause)
        value=(next(x for x in default.groups() if x is not None).replace("::TEXT","") if default else None)
        result[name]=(t,("NOT NULL" in clause or "PRIMARY KEY" in clause),value)
    return result
expected=fields(re.search(r"CREATE TABLE IF NOT EXISTS \{table\} \((.*?)\n\s*\)","\n"+py,re.S)[1],r"\{(\w+)\} (.+)")
tables=re.findall(r'CREATE TABLE public\."(OPERATOR_\d+)" \((.*?)\n\);',sql,re.S)
for name,ddl in tables:
    actual=fields(ddl,r'"(\w+)" (.+)')
    keys=re.findall(r'ALTER TABLE ONLY public\."'+name+r'"\s+ADD CONSTRAINT "[^"]+" PRIMARY KEY \("([^"]+)"\);',sql)
    print(name,"columns",len(actual),"missing",sorted(expected.keys()-actual.keys()),"extra",sorted(actual.keys()-expected.keys()),"primary_key",keys)
    for i,k in enumerate(("type","not_null","default")):
        print(k,"differences",[(f,expected[f][i],actual[f][i]) for f in expected.keys()&actual.keys() if expected[f][i]!=actual[f][i]])
    print("same_column_order",list(actual)==list(expected))
print("backup_order",", ".join(fields(tables[0][1],r'"(\w+)" (.+)')))
print("source_order",", ".join(expected))
'@ | .\.venv\Scripts\python.exe -I -B -S -
```

```text
OPERATOR_1 columns 14 missing [] extra [] primary_key ['NIK']
OPERATOR_2 columns 14 missing [] extra [] primary_key ['NIK']
type differences []
not_null differences []
default differences [('OPERATOR', "''", None)]
same_column_order False
backup_order NIK, OPERATOR, KUOTA, MAX_KUOTA, CONFLICT, PROBLEM, UPDATED_TIME, CREATED_TIME, NAMA_KONSUMER, STATUS_CODE, STATUS_CODE_DESCRIPTION, LAST_TRANSACTION_TIME, PREVIOUS_TRANSACTION_TIME, JENIS_PENGGUNA
source_order OPERATOR, NIK, NAMA_KONSUMER, JENIS_PENGGUNA, KUOTA, MAX_KUOTA, CONFLICT, STATUS_CODE, STATUS_CODE_DESCRIPTION, PROBLEM, LAST_TRANSACTION_TIME, PREVIOUS_TRANSACTION_TIME, UPDATED_TIME, CREATED_TIME
```

## B12

```powershell
rg -n 'RENAME COLUMN|existing_columns|ADD COLUMN|SET DEFAULT|INSERT INTO \{table\} AS target|record\.operator|operator=target\.operator_name|column_name.lower\(' src/infrastructure/database/operator_store.py
```

```text
307:            operator=target.operator_name,
798:                record.operator,
967:            column_name.lower(): sql.Identifier(column_name)
1026:                sql.SQL("ALTER TABLE {table} RENAME COLUMN {old} TO {new}").format(
1067:            if column_name in existing_columns:
1070:                sql.SQL("ALTER TABLE {table} ADD COLUMN {column} {column_type}").format(
1186:            INSERT INTO {table} AS target (
```

## B13

```powershell
rg -n -F 'Suppl' docs/MODERNIZATION_PLAN.md | Select-Object -First 4
```

```text
[no stdout]
```

## B14

```powershell
Get-Content -Raw -Encoding UTF8 -LiteralPath docs/MODERNIZATION_PLAN.md
```

```text
# TaskBot modernization plan
```

</details>
