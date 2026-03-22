# Mission: SQL Optimization Research
Your goal is to find the fastest possible version of `target_function.sql`.

## The Constraints
1. **Integrity First:** The data returned must be IDENTICAL to the original.
2. **Method:** You must use the `EXCEPT ALL` approach to verify results.
3. **Budget:** You should run as many experiments as possible until performance plateaus.
4. **Goal:** Query should run in ms.

## The Research Loop
1. **Analyze (Required):** Run `python analyzer.py` using the same SQL Server connection pattern from `benchmark.py` to profile bottlenecks in `target_function.sql`.
2. **Inspect Metadata (Required):** Use `analyzer.py` output to review object types, table/view references, row counts (when available), and index coverage for referenced objects.
3. **Hypothesize (Evidence-Driven):** Propose one bottleneck hypothesis backed by analyzer evidence (section timing, `STATISTICS IO/TIME`, and metadata/index findings).
4. **Log Findings:** Add the analyzer findings and hypothesis to `research_log.md` in markdown before editing the query.
5. **Edit:** Modify `target_function.sql` with one architectural improvement. You may reorder query sections (including expensive function-call placement) when semantically equivalent and required.
6. **Safety Guardrail:** Never alter database structure or data. `analyzer.py` must remain read-only; no DDL/DML, no schema/index/table changes.
7. **Test:** Run `python benchmark.py`.
8. **Evaluate:** If the script says `VALIDATION PASSED` and time is lower: **COMMIT** the change. If `VALIDATION FAILED` or time is higher: **REVERT** to the previous best version.
9. **Repeat:** Continue analyzer -> hypothesis -> single change -> benchmark cycles until performance plateaus.
