# 🔬 SQL Research Lab

A closed-loop system that turns an AI agent into an autonomous SQL Research Scientist. It iteratively optimizes a slow query while guaranteeing data integrity — no row left behind.

> In our first real incident, this lab took a query from **12,000 ms → 180 ms** in under an hour with zero data regressions.

---

## Architecture

The lab enforces three strict rules on every optimization attempt:

| Component | Role | File |
|---|---|---|
| ⏱️ **The Stopwatch** | Clears cache, measures execution time, and reports a stable average score. | `benchmark.py` |
| 🛡️ **The Integrity Guard** | Compares candidate results against the baseline using `EXCEPT ALL` multiset semantics. One mismatched row = instant rejection. | `benchmark.py` |
| 🔎 **The X-Ray** | Profiles CTE timings, table metadata, index coverage, and `STATISTICS IO/TIME` output so the AI knows *where* the bottleneck is. | `analyzer.py` |

The AI agent follows the research loop defined in [`AGENT_INSTRUCTIONS.md`](AGENT_INSTRUCTIONS.md): **Analyze → Hypothesize → Edit → Benchmark → Commit or Revert → Repeat.**

---

## Quick Start

### Prerequisites

- Python 3.9+
- [ODBC Driver 18 for SQL Server](https://learn.microsoft.com/en-us/sql/connect/odbc/download-odbc-driver-for-sql-server)
- A SQL Server (or Azure SQL) database you can query

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure your connection

```bash
export SQL_HOST="your-server.database.windows.net"
export SQL_DB="YourDatabase"
export SQL_USER="your_user"
export SQL_PASSWORD="your_password"
```

### 3. Add your queries

- Paste the **original slow query** into `original_baseline.sql`.
- Copy the same query into `target_function.sql` (the AI edits this copy).

### 4. Run the lab

```bash
# Profile bottlenecks
python analyzer.py

# Validate integrity + measure performance
python benchmark.py
```

Point your AI agent (Claude, GPT, Copilot, etc.) at this repo with the instructions in `AGENT_INSTRUCTIONS.md` and let it loop.

---

## File Structure

```
├── analyzer.py              # 🔎 Read-only query profiler
├── benchmark.py             # ⏱️🛡️ Integrity check + performance score
├── AGENT_INSTRUCTIONS.md    # Research loop policy for the AI agent
├── original_baseline.sql    # Your original (slow) query — do not edit
├── target_function.sql      # The query the AI optimizes
├── target_best.sql          # Checkpoint of the best version so far
├── requirements.txt         # Python dependencies
└── analyzer_log.md          # Auto-generated profiler output (gitignored)
```

---

## Safety Recommendations

> ⚠️ **Sandbox only.** Never point an autonomous agent at a production database. Use a dedicated test environment or Docker container.

> 🔒 **Use dummy data.** Generate synthetic test data so your research stays private and secure.

> 📊 **Scale matters.** Ensure test data is large enough to trigger the database optimizer. Testing on 10 rows won't reveal real bottlenecks.

> 🧠 **Human review.** Always have an engineer review the winning query before deploying to production.

---

## License

[MIT](LICENSE)
