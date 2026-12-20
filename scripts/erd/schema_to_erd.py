#!/usr/bin/env python3
"""contracts/schema.sql 에서 Mermaid ERD 를 자동으로 만든다.

사용: python3 scripts/schema_to_erd.py contracts/schema.sql > docs/diagrams/erd.generated.mmd

지원하는 것 (일반적인 PostgreSQL 작성 방식):
  create table [if not exists] [schema.]이름 ( ... );
  칸 정의의 primary key / references 표(칸)
  표 제약: primary key (칸), foreign key (칸) references 표(칸)
  alter table ... add column / add [constraint x] foreign key / drop column (마이그레이션에서 뒤에 붙인 것)
  Alembic 프로젝트라면: alembic upgrade head --sql > contracts/schema.sql 로 만든 SQL을 그대로 넣어도 된다
지원하지 않는 문법이 있으면 그 줄은 건너뛰고, 결과 맨 위 주석에 경고를 남긴다.
"""
import re
import sys

KEYWORDS = {"primary", "foreign", "constraint", "unique", "check", "exclude"}


def strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
    return re.sub(r"--[^\n]*", "", sql)


def split_top_level(body: str):
    parts, depth, cur = [], 0, []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


def bare(name: str) -> str:
    return name.strip().strip('"').split(".")[-1]


def mermaid_type(raw: str) -> str:
    t = raw.lower()
    arr = "[]" if "[]" in t else ""
    t = re.sub(r"\(.*?\)", "", t).replace("[]", "").strip()
    t = {"timestamp with time zone": "timestamptz", "character varying": "varchar",
         "double precision": "double"}.get(t, t)
    t = re.sub(r"[^a-z0-9_]", "_", t.split(" ")[0]) or "unknown"
    return t + arr


def parse(sql: str):
    tables, rels, warnings = {}, [], []
    pattern = re.compile(
        r"create\s+table\s+(?:if\s+not\s+exists\s+)?([\w.\"]+)\s*\((.*?)\)\s*;", re.I | re.S)
    for m in pattern.finditer(strip_comments(sql)):
        tname = bare(m.group(1))
        cols, pks, fks = [], set(), {}
        for item in split_top_level(m.group(2)):
            low = item.lower()
            first = low.split()[0] if low.split() else ""
            if first in KEYWORDS:
                pk = re.search(r"primary\s+key\s*\(([^)]*)\)", item, re.I)
                if pk:
                    pks.update(bare(c) for c in pk.group(1).split(","))
                fk = re.search(r"foreign\s+key\s*\(([^)]*)\)\s*references\s+([\w.\"]+)", item, re.I)
                if fk:
                    for c in fk.group(1).split(","):
                        fks[bare(c)] = bare(fk.group(2))
                continue
            cm = re.match(r'("?[\w]+"?)\s+(.+?)(?=\s+(?:primary|references|not|null|default|unique|check|generated|constraint|collate)\b|$)',
                          item, re.I | re.S)
            if not cm:
                warnings.append(f"{tname}: 읽지 못한 줄 '{item[:40]}'")
                continue
            col, ctype = bare(cm.group(1)), mermaid_type(cm.group(2))
            if re.search(r"\bprimary\s+key\b", item, re.I):
                pks.add(col)
            ref = re.search(r"\breferences\s+([\w.\"]+)", item, re.I)
            if ref:
                fks[col] = bare(ref.group(1))
            cols.append((col, ctype))
        tables[tname] = (cols, pks, fks)

    # 마이그레이션이 뒤에서 붙인 것: ALTER TABLE ... ADD COLUMN / ADD [CONSTRAINT x] FOREIGN KEY / DROP COLUMN
    clean = strip_comments(sql)
    for m in re.finditer(r"alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?([\w.\"]+)\s+(.*?);", clean, re.I | re.S):
        tname = bare(m.group(1))
        if tname not in tables:
            warnings.append(f"ALTER 대상 표 없음: {tname}")
            continue
        cols, pks, fks = tables[tname]
        for action in split_top_level(m.group(2)):
            add_col = re.match(r'add\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?("?\w+"?)\s+(.+)', action, re.I | re.S)
            add_fk = re.search(r"foreign\s+key\s*\(([^)]*)\)\s*references\s+([\w.\"]+)", action, re.I)
            drop_col = re.match(r'drop\s+(?:column\s+)?(?:if\s+exists\s+)?("?\w+"?)', action, re.I)
            if add_fk:
                for c in add_fk.group(1).split(","):
                    fks[bare(c)] = bare(add_fk.group(2))
            elif add_col and add_col.group(1).lower() not in ("constraint", "primary", "unique", "check"):
                col = bare(add_col.group(1))
                if col not in {c for c, _ in cols}:
                    cols.append((col, mermaid_type(re.split(r"\s+(?:not|null|default|references|primary|unique|check)\b", add_col.group(2), maxsplit=1, flags=re.I)[0])))
                ref = re.search(r"\breferences\s+([\w.\"]+)", action, re.I)
                if ref:
                    fks[col] = bare(ref.group(1))
            elif drop_col and drop_col.group(1).lower() != "constraint":
                col = bare(drop_col.group(1))
                cols[:] = [(c, t) for c, t in cols if c != col]
                fks.pop(col, None)

    tables.pop("alembic_version", None)  # 마이그레이션 도구의 내부 표
    for tname, (cols, pks, fks) in tables.items():
        for col, target in fks.items():
            rels.append((target, tname, col))
    return tables, rels, warnings


def render(tables, rels, warnings) -> str:
    out = ["%% 자동 생성 파일: scripts/erd/schema_to_erd.py 가 alembic upgrade head --sql 결과에서 만듦. 직접 고치지 말 것."]
    out += [f"%% 경고: {w}" for w in warnings]
    out.append("erDiagram")
    for t, (cols, pks, fks) in tables.items():
        out.append(f"    {t} {{")
        for c, ty in cols:
            keys = ",".join(k for k, on in (("PK", c in pks), ("FK", c in fks)) if on)
            out.append(f"        {ty} {c}{(' ' + keys) if keys else ''}")
        out.append("    }")
    for target, source, col in rels:
        if target not in tables:
            out.append(f"    %% {source}.{col} → {target} (schema.sql에 없는 표)")
            continue
        out.append(f'    {target} ||--o{{ {source} : "{col}"')
    return "\n".join(out) + "\n"


def render_json(tables, rels, warnings) -> str:
    import json
    return json.dumps({
        "tables": [{"name": t, "columns": [
            {"name": c, "type": ty, "key": ",".join(k for k, on in (("PK", c in pks), ("FK", c in fks)) if on)}
            for c, ty in cols]} for t, (cols, pks, fks) in tables.items()],
        "relations": [{"parent": p, "child": ch, "column": col} for p, ch, col in rels if p in tables],
        "warnings": warnings,
    }, ensure_ascii=False)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = args[0] if args else "contracts/schema.sql"
    with open(path, encoding="utf-8") as f:
        parsed = parse(f.read())
    # --json: scripts/erd_layout.js(보고서용 배치 그림)가 읽는 형식
    sys.stdout.write(render_json(*parsed) if "--json" in sys.argv else render(*parsed))
