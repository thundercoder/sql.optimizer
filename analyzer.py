import argparse
import datetime as dt
import re
import time
from typing import Dict, List, Optional, Sequence, Tuple

import pyodbc

from benchmark import DB_CONFIG, build_connection_string


def read_sql_file(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip().rstrip(";")


def split_cte_sql(sql_text: str) -> Tuple[str, str, str]:
    upper = sql_text.upper()
    with_pos = upper.find("\nWITH ")
    if with_pos == -1:
        with_pos = upper.find("WITH ")
    if with_pos == -1:
        raise ValueError("Could not find WITH clause in SQL file.")

    declare_sql = sql_text[:with_pos].strip()
    with_and_select = sql_text[with_pos:].lstrip()

    depth = 0
    select_pos: Optional[int] = None
    for i, ch in enumerate(with_and_select):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and with_and_select[i : i + 6].upper() == "SELECT":
            select_pos = i
            break

    if select_pos is None:
        raise ValueError("Could not isolate final SELECT after CTE definitions.")

    cte_block = with_and_select[:select_pos].rstrip().rstrip(",")
    final_select = with_and_select[select_pos:].strip()
    return declare_sql, cte_block, final_select


def parse_cte_names(cte_block: str) -> List[str]:
    pattern = re.compile(r"(?:WITH|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s+AS\s*\(", re.IGNORECASE)
    return [m.group(1) for m in pattern.finditer(cte_block)]


def parse_referenced_dbo_objects(sql_text: str) -> List[str]:
    pattern = re.compile(r"\bdbo\.([A-Za-z_][A-Za-z0-9_]*)\b", re.IGNORECASE)
    names = {m.group(1) for m in pattern.finditer(sql_text)}
    return sorted(names)


def execute_timed_select(cursor: pyodbc.Cursor, sql_text: str) -> Tuple[float, List[tuple], str]:
    cursor.execute("SET NOCOUNT ON;")
    cursor.execute("SET STATISTICS IO ON;")
    cursor.execute("SET STATISTICS TIME ON;")

    start = time.perf_counter()
    cursor.execute(sql_text)
    rows: List[tuple] = []

    try:
        rows = cursor.fetchall()
    except pyodbc.ProgrammingError:
        # Some batches might not return rows directly.
        rows = []

    elapsed_ms = (time.perf_counter() - start) * 1000
    messages = "\n".join(msg[1] if isinstance(msg, tuple) else str(msg) for msg in cursor.messages)

    cursor.execute("SET STATISTICS TIME OFF;")
    cursor.execute("SET STATISTICS IO OFF;")
    return elapsed_ms, rows, messages


def collect_object_metadata(cursor: pyodbc.Cursor, object_names: Sequence[str]) -> Dict[str, Dict[str, object]]:
    metadata: Dict[str, Dict[str, object]] = {}
    for name in object_names:
        cursor.execute(
            """
            SELECT
                s.name AS schema_name,
                o.name AS object_name,
                o.type_desc,
                SUM(CASE WHEN p.index_id IN (0, 1) THEN p.row_count ELSE 0 END) AS approx_rows
            FROM sys.objects o
            JOIN sys.schemas s ON s.schema_id = o.schema_id
            LEFT JOIN sys.dm_db_partition_stats p ON p.object_id = o.object_id
            WHERE s.name = 'dbo' AND o.name = ?
            GROUP BY s.name, o.name, o.type_desc
            """,
            name,
        )
        row = cursor.fetchone()
        if not row:
            metadata[name] = {
                "type_desc": "NOT_FOUND",
                "approx_rows": None,
                "indexes": [],
            }
            continue

        try:
            cursor.execute(
                """
                SELECT
                    i.name AS index_name,
                    i.type_desc,
                    i.is_unique,
                    STRING_AGG(
                        c.name + CASE WHEN ic.is_included_column = 1 THEN ' (INCLUDE)' ELSE '' END,
                        ', '
                    ) WITHIN GROUP (ORDER BY ic.key_ordinal, ic.index_column_id) AS columns_desc
                FROM sys.indexes i
                JOIN sys.index_columns ic
                  ON ic.object_id = i.object_id
                 AND ic.index_id = i.index_id
                JOIN sys.columns c
                  ON c.object_id = ic.object_id
                 AND c.column_id = ic.column_id
                WHERE i.object_id = OBJECT_ID('dbo.' + ?)
                  AND i.index_id > 0
                  AND i.is_hypothetical = 0
                GROUP BY i.name, i.type_desc, i.is_unique
                ORDER BY i.name
                """,
                name,
            )
            indexes = cursor.fetchall()
        except pyodbc.Error:
            # Fallback for older compatibility levels without STRING_AGG.
            cursor.execute(
                """
                SELECT
                    i.name AS index_name,
                    i.type_desc,
                    i.is_unique,
                    c.name AS column_name,
                    ic.key_ordinal,
                    ic.index_column_id,
                    ic.is_included_column
                FROM sys.indexes i
                JOIN sys.index_columns ic
                  ON ic.object_id = i.object_id
                 AND ic.index_id = i.index_id
                JOIN sys.columns c
                  ON c.object_id = ic.object_id
                 AND c.column_id = ic.column_id
                WHERE i.object_id = OBJECT_ID('dbo.' + ?)
                  AND i.index_id > 0
                  AND i.is_hypothetical = 0
                ORDER BY i.name, ic.key_ordinal, ic.index_column_id
                """,
                name,
            )
            raw_rows = cursor.fetchall()
            grouped: Dict[Tuple[str, str, bool], List[str]] = {}
            for r in raw_rows:
                key = (r.index_name, r.type_desc, r.is_unique)
                col = f"{r.column_name} (INCLUDE)" if r.is_included_column else r.column_name
                grouped.setdefault(key, []).append(col)

            class IndexRow:
                def __init__(self, index_name: str, type_desc: str, is_unique: bool, columns_desc: str):
                    self.index_name = index_name
                    self.type_desc = type_desc
                    self.is_unique = is_unique
                    self.columns_desc = columns_desc

            indexes = [IndexRow(k[0], k[1], k[2], ", ".join(cols)) for k, cols in grouped.items()]
        metadata[name] = {
            "type_desc": row.type_desc,
            "approx_rows": row.approx_rows,
            "indexes": indexes,
        }
    return metadata


def markdown_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    head = "| " + " | ".join(headers) + " |"
    sep = "|" + "|".join(["---"] * len(headers)) + "|"
    body = ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join([head, sep] + body)


def run_analysis(sql_file: str, log_file: str, no_exec: bool) -> None:
    sql_text = read_sql_file(sql_file)
    declare_sql, cte_block, final_select = split_cte_sql(sql_text)
    cte_names = parse_cte_names(cte_block)
    dbo_objects = parse_referenced_dbo_objects(sql_text)

    report_lines: List[str] = []
    report_lines.append(f"# SQL Analyzer Log - {dt.datetime.utcnow().isoformat()}Z")
    report_lines.append("")
    report_lines.append("## Scope")
    report_lines.append(f"- SQL file: `{sql_file}`")
    report_lines.append(f"- CTEs found: {len(cte_names)}")
    report_lines.append(f"- Referenced dbo objects: {len(dbo_objects)}")
    report_lines.append("- Analyzer mode: read-only metadata and timing diagnostics")
    report_lines.append("")

    report_lines.append("## Parsed CTEs")
    if cte_names:
        report_lines.append("- " + "\n- ".join(f"`{name}`" for name in cte_names))
    else:
        report_lines.append("- No CTE names parsed")
    report_lines.append("")

    if no_exec:
        report_lines.append("## Execution")
        report_lines.append("- Skipped database execution (`--no-exec` set).")
        report_lines.append("")
    else:
        conn_str = build_connection_string(DB_CONFIG)
        conn = pyodbc.connect(conn_str, autocommit=True)
        cur = conn.cursor()

        full_sql = f"{declare_sql}\n{cte_block}\n{final_select}" if declare_sql else f"{cte_block}\n{final_select}"
        full_elapsed, full_rows, full_stats = execute_timed_select(cur, full_sql)

        report_lines.append("## Full Query Timing")
        report_lines.append(markdown_table(
            ["Probe", "Elapsed (ms)", "Rows Returned"],
            [["Final SELECT", f"{full_elapsed:.2f}", len(full_rows)]],
        ))
        report_lines.append("")

        cte_rows: List[List[object]] = []
        cte_stats: List[Tuple[str, str]] = []
        for name in cte_names:
            probe_sql = (
                f"{declare_sql}\n{cte_block}\nSELECT COUNT_BIG(*) AS [RowCount] FROM {name};"
                if declare_sql
                else f"{cte_block}\nSELECT COUNT_BIG(*) AS [RowCount] FROM {name};"
            )
            try:
                elapsed, probe_rows, stats = execute_timed_select(cur, probe_sql)
                row_count = probe_rows[0][0] if probe_rows else 0
                cte_rows.append([name, row_count, f"{elapsed:.2f}", "OK"])
                cte_stats.append((name, stats))
            except Exception as exc:
                cte_rows.append([name, "n/a", "n/a", f"ERROR: {exc}"])

        report_lines.append("## CTE Probe Timings")
        report_lines.append(markdown_table(
            ["CTE", "RowCount", "Elapsed (ms)", "Status"],
            cte_rows,
        ))
        report_lines.append("")

        metadata = collect_object_metadata(cur, dbo_objects)
        object_rows = []
        for obj in dbo_objects:
            m = metadata[obj]
            object_rows.append([f"dbo.{obj}", m["type_desc"], m["approx_rows"]])

        report_lines.append("## Referenced Objects")
        report_lines.append(markdown_table(
            ["Object", "Type", "Approx Rows"],
            object_rows,
        ))
        report_lines.append("")

        report_lines.append("## Index Coverage")
        for obj in dbo_objects:
            report_lines.append(f"### dbo.{obj}")
            idx = metadata[obj]["indexes"]
            if not idx:
                report_lines.append("- No index metadata found.")
                report_lines.append("")
                continue
            idx_rows = [[r.index_name, r.type_desc, r.is_unique, r.columns_desc] for r in idx]
            report_lines.append(markdown_table(
                ["Index", "Type", "Unique", "Columns"],
                idx_rows,
            ))
            report_lines.append("")

        report_lines.append("## STATISTICS IO/TIME (Raw)")
        report_lines.append("### Final SELECT")
        report_lines.append("```text")
        report_lines.append(full_stats or "(no statistics messages captured)")
        report_lines.append("```")
        report_lines.append("")

        for name, stats in cte_stats:
            report_lines.append(f"### {name}")
            report_lines.append("```text")
            report_lines.append(stats or "(no statistics messages captured)")
            report_lines.append("```")
            report_lines.append("")

        conn.close()

    with open(log_file, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines).rstrip() + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Read-only SQL bottleneck analyzer for target_function.sql")
    parser.add_argument("--sql-file", default="target_function.sql", help="Path to SQL file to analyze")
    parser.add_argument("--log-file", default="analyzer_log.md", help="Path to markdown report output")
    parser.add_argument("--no-exec", action="store_true", help="Skip DB execution and only output parsed structure")
    args = parser.parse_args()

    run_analysis(args.sql_file, args.log_file, args.no_exec)
    print(f"Analyzer log written to {args.log_file}")


