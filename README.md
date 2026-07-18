# KMAXOMDTESTS

Automated OpenMetadata data quality test suite creation via REST API, with
custom SQL tests, for **MySQL 8.0** — designed to plug into a **dbt** workflow.

```
dbt project (manifest.json) ─┐
                             ├─► om_quality_sync.py ──► OpenMetadata REST API
YAML test spec (custom SQL) ─┘        │
                                      ├─► Executable TestSuites (per table)
                                      ├─► TestCases (built-in tableCustomSQLQuery)
                                      └─► TestSuite pipeline (scheduled run)
```

## How it works

Three OpenMetadata API objects are involved:

| Object                     | Role                                                                                         |
| -------------------------- | -------------------------------------------------------------------------------------------- |
| **TestDefinition**         | Rule logic. This repo uses the built-in `tableCustomSQLQuery` — no custom definition needed. |
| **TestSuite** (executable) | Grouping bound to one table; runnable by OpenMetadata on a schedule.                         |
| **TestCase**               | A definition applied to a table with concrete parameters.                                    |

**Test convention:** each custom SQL query selects *violations*. Zero rows
returned = test passes (or the result is compared to `threshold` with
`operator`).

### `tableCustomSQLQuery` parameters

| Parameter             | Values                                       | Meaning                                         |
| --------------------- | -------------------------------------------- | ----------------------------------------------- |
| `sqlExpression`       | any MySQL 8 SQL                              | **Required.** Query that returns "bad" rows     |
| `strategy`            | `ROWS` (default) / `COUNT`                   | Count returned rows vs. `SELECT COUNT(...)`     |
| `operator`            | `==`, `&gt;`, `&gt;=`, `&lt;`, `&lt;=`, `!=` | Compare result to threshold                     |
| `threshold`           | number, default `0`                          | Passes when `result &lt;operator&gt; threshold` |
| `partitionExpression` | e.g. `DATE(updated_at)`                      | Optional, for passed/failed row sampling        |

## Files

| File                  | Purpose                                                                |
| --------------------- | ---------------------------------------------------------------------- |
| `om_quality_sync.py`  | Main sync script — creates suites, test cases, schedules (idempotent). |
| `manifest_to_spec.py` | Generates `quality_spec.yml` from dbt `target/manifest.json`.          |
| `quality_spec.yml`    | Sample test spec — the file your team maintains.                       |
| `requirements.txt`    | Python dependencies (`requests`, `PyYAML`).                            |

## Setup

```bash
pip install -r requirements.txt

export OM_HOST="http://localhost:8585"
# OpenMetadata UI → Settings → Bots → ingestion-bot → copy JWT token
export OM_TOKEN="&lt;bot-jwt-token&gt;"
```

## Usage

```bash
# 1. (optional) generate spec skeleton from dbt models
dbt compile
python manifest_to_spec.py --service mysql_prod --out quality_spec.yml

# 2. edit quality_spec.yml — add your custom SQL tests

# 3. sync into OpenMetadata (safe to re-run; upserts)
python om_quality_sync.py quality_spec.yml
```

### Declaring tests in dbt schema.yml

`manifest_to_spec.py` picks up tests declared under model `meta`:

```yaml
models:
  - name: orders
    meta:
      om_quality:
        - name: orders_no_negative_amounts
          sql: |
            SELECT order_id, amount FROM analytics.orders
            WHERE amount &lt; 0
        - name: orders_daily_volume_floor
          strategy: COUNT
          operator: "&gt;="
          threshold: 100
          sql: |
            SELECT COUNT(*) FROM analytics.orders
            WHERE DATE(created_at) = CURDATE() - INTERVAL 1 DAY
```

## Two execution modes

**A — OpenMetadata executes (default).** If a table has a `schedule:` in the
spec, the script creates a `TestSuite` ingestion pipeline; OpenMetadata runs
the SQL against MySQL on that cron with history/alerts/incidents in the UI.
Trigger ad-hoc runs:

```bash
curl -X POST "$OM_HOST/api/v1/services/ingestionPipelines/trigger/&lt;pipelineId&gt;" \
  -H "Authorization: Bearer $OM_TOKEN"
```

**B — CI executes and pushes results.** When OpenMetadata cannot reach MySQL,
run the SQL yourself and push the outcome:

```bash
curl -X PUT "$OM_HOST/api/v1/dataQuality/testCases/&lt;testCaseFQN&gt;/testCaseResult" \
  -H "Authorization: Bearer $OM_TOKEN" -H "Content-Type: application/json" \
  -d '{
        "timestamp": '"$(date +%s000)"',
        "testCaseStatus": "Failed",
        "result": "Found 42 rows violating amount &lt; 0",
        "testResultValue": [{"name": "failedRows", "value": "42"}]
      }'
```

`testCaseStatus` ∈ `Success` | `Failed` | `Aborted`; `timestamp` is epoch
**milliseconds**.

## MySQL 8.0 notes

- **FQN format:** `service.database.schema.table`. OpenMetadata models a
  MySQL database as *both* the OM database and the OM schema, so FQNs often
  look like `service.analytics.analytics.orders` (or `service.default.analytics.orders`
  when `databaseName` is unset on the connection). `om_quality_sync.py`
  probes the real FQN via `GET /tables/name/{fqn}` instead of assuming.
- **Connection:** `type: Mysql`, `scheme: mysql+pymysql`,
  `hostPort: host:3306`, set `databaseSchema` to your MySQL database.
  MySQL 8 `caching_sha2_password` auth works with current `pymysql`.
- **SQL dialect:** `sqlExpression` is sent verbatim to MySQL — CTEs, window
  functions, `DATE()` etc. all work. Backtick-quote special identifiers.
- **Permissions:** the connection user needs `SELECT` on tested tables
  (plus `CREATE TEMPORARY TABLES` if you enable row-level pass/fail sampling).

## API quick reference

| Action                  | Endpoint                                                               |
| ----------------------- | ---------------------------------------------------------------------- |
| Custom TestDefinition   | `POST /api/v1/dataQuality/testDefinitions`                             |
| Executable suite        | `POST /api/v1/dataQuality/testSuites/executable`                       |
| Create/upsert test case | `PUT /api/v1/dataQuality/testCases`                                    |
| Push result             | `PUT /api/v1/dataQuality/testCases/{FQN}/testCaseResult`               |
| Schedule execution      | `POST /api/v1/services/ingestionPipelines` (`pipelineType: TestSuite`) |

`entityLink` format: `&lt;#E::table::&lt;fqn&gt;&gt;` (the `&lt;&gt;` wrapper is mandatory);
column-level tests append `::columns::&lt;columnName&gt;`.