#!/usr/bin/env python3
"""Generate quality_spec.yml skeleton from dbt target/manifest.json.
Tests can be declared in dbt schema.yml under model meta.om_quality."""
import argparse, json
import yaml

def model_tests(node):
    meta = (node.get("meta") or {}).get("om_quality") or []
    tests = []
    for t in meta:
        entry = {"name": t["name"], "sql": t["sql"].strip()}
        for opt in ("description", "strategy", "operator", "threshold"):
            if t.get(opt) is not None:
                entry[opt] = t[opt]
        tests.append(entry)
    return tests

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--service", required=True, help="OpenMetadata database service name")
    ap.add_argument("--manifest", default="target/manifest.json")
    ap.add_argument("--out", default="quality_spec.yml")
    ap.add_argument("--schedule", default=None, help="cron, e.g. '0 6 * * *'")
    args = ap.parse_args()

    manifest = json.load(open(args.manifest))
    tables = []
    for node in manifest.get("nodes", {}).values():
        if node.get("resource_type") != "model":
            continue
        # dbt-mysql: node database/schema both resolve to the MySQL database
        entry = {
            "database": node.get("database") or node.get("schema"),
            "table": node["name"],
            "tests": model_tests(node),
        }
        if args.schedule:
            entry["schedule"] = args.schedule
        tables.append(entry)

    with open(args.out, "w") as f:
        yaml.safe_dump({"service": args.service, "tables": tables}, f,
                       sort_keys=False, allow_unicode=True, width=120)
    print(f"wrote {args.out} with {len(tables)} tables")

if __name__ == "__main__":
    main()