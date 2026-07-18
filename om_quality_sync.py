#!/usr/bin/env python3
"""Sync custom-SQL data quality tests into OpenMetadata from a YAML spec."""

import json, sys, time
import requests
import yaml

OM_HOST = "http://localhost:8585"
OM_TOKEN = "<bot-jwt-token>"  # Settings > Bots > ingestion-bot
HEADERS = {"Authorization": f"Bearer {OM_TOKEN}", "Content-Type": "application/json"}
API = f"{OM_HOST}/api/v1"


# ---------------------------------------------------------------- helpers
def req(method, path, **kw):
    r = requests.request(method, f"{API}{path}", headers=HEADERS, timeout=30, **kw)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json() if r.text else {}


def get_suite(name):
    return req("GET", f"/dataQuality/testSuites/name/{name}")


def ensure_executable_suite(table_fqn: str) -> dict:
    """Executable suite bound to one table (runs inside OpenMetadata)."""
    name = f"{table_fqn}.qualitySuite"
    existing = get_suite(name)
    if existing:
        return existing
    return req(
        "POST",
        "/dataQuality/testSuites/executable",
        json={
            "name": name,
            "description": f"Auto-managed quality suite for {table_fqn}",
            "executableEntityReference": table_fqn,  # table FQN string
        },
    )


def resolve_table_fqn(service: str, database: str, table: str) -> str:
    """
    MySQL quirk: OpenMetadata models a MySQL database as BOTH the OM
    'database' and the OM 'schema', so candidates include the duplicated
    and the 'default' variants. We ask OM which one actually exists.
    """
    candidates = [
        f"{service}.{database}.{database}.{table}",  # databaseName set to the MySQL db
        f"{service}.default.{database}.{table}",  # databaseName unset -> 'default'
        f"{service}.{database}.{table}",  # flattened (older connectors)
    ]
    for fqn in candidates:
        if req("GET", f"/tables/name/{fqn}"):
            return fqn
    raise LookupError(f"Table not found in OM. Tried: {candidates}")


def upsert_custom_sql_case(suite_fqn: str, table_fqn: str, t: dict) -> dict:
    """PUT = create-or-update, so re-runs are safe."""
    params = [{"name": "sqlExpression", "value": t["sql"]}]
    if t.get("strategy"):
        params.append({"name": "strategy", "value": t["strategy"]})
    if t.get("operator"):
        params.append({"name": "operator", "value": t["operator"]})
    if t.get("threshold") is not None:
        params.append({"name": "threshold", "value": str(t["threshold"])})
    body = {
        "name": t["name"],
        "description": t.get("description", ""),
        "testDefinition": "tableCustomSQLQuery",  # built-in definition FQN
        "testSuite": suite_fqn,
        "entityLink": f"<#E::table::{table_fqn}>",  # <> wrapper is mandatory
        "parameterValues": params,
    }
    return req("PUT", "/dataQuality/testCases", json=body)


def ensure_pipeline(suite: dict, cron: str) -> dict:
    """Create a TestSuite ingestion pipeline so OM executes the suite on a schedule."""
    pname = f"{suite['name']}_pipeline"
    existing = req("GET", f"/services/ingestionPipelines/name/{pname}")
    if existing:
        return existing
    return req(
        "POST",
        "/services/ingestionPipelines",
        json={
            "name": pname,
            "pipelineType": "TestSuite",
            "sourceConfig": {"config": {"type": "TestSuite"}},
            "service": {"id": suite["id"], "type": "testSuite"},
            "airflowConfig": {"scheduleInterval": cron, "retries": 1},
            "loggerLevel": "INFO",
            "enabled": True,
        },
    )


# ---------------------------------------------------------------- main
def main(spec_path: str):
    spec = yaml.safe_load(open(spec_path))
    for tbl in spec["tables"]:
        fqn = tbl.get("fqn") or resolve_table_fqn(
            spec["service"], tbl["database"], tbl["table"]
        )
        suite = ensure_executable_suite(fqn)
        print(f"suite  : {suite['fullyQualifiedName']}")
        for t in tbl["tests"]:
            tc = upsert_custom_sql_case(suite["fullyQualifiedName"], fqn, t)
            print(
                f"  case : {tc['fullyQualifiedName']}  [{tc['testDefinition']['name']}]"
            )
        if tbl.get("schedule"):
            p = ensure_pipeline(suite, tbl["schedule"])
            print(f"  pipe : {p['name']}  ({tbl['schedule']})")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "quality_spec.yml")
