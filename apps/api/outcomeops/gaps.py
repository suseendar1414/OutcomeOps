"""Gap rules: each cypher/gaps/*.cypher file is one rule.

A rule starts with `// name:`, `// severity:` (high, medium or low) and `// fix:`
lines, and returns one row per node it checks: the node as `n`, and a boolean `ok`.
"""
import re
from pathlib import Path

SEVERITIES = ["high", "medium", "low"]


def _load(path):
    query = path.read_text()
    meta = dict(re.findall(r"^// (name|severity|fix): (.+)$", query, re.M))
    if meta.keys() != {"name", "severity", "fix"} or meta["severity"] not in SEVERITIES:
        raise ValueError(f"{path.name}: needs name, severity ({'/'.join(SEVERITIES)}) and fix")
    return {"rule": path.stem, **meta, "query": query}


RULES = [_load(p) for p in sorted((Path(__file__).parent / "cypher/gaps").glob("*.cypher"))]


def order(gap):
    return SEVERITIES.index(gap["severity"]), gap["rule"], gap["node"]["id"]


def scan(tx):
    checks, gaps = 0, []
    for rule in RULES:
        for row in tx.run(rule["query"]):
            checks += 1
            if not row["ok"]:
                node = row["n"]
                gaps.append({
                    "rule": rule["rule"],
                    "name": rule["name"],
                    "severity": rule["severity"],
                    "fix": rule["fix"],
                    "node": {"id": node["id"], "type": next(iter(node.labels)), "name": node["name"]},
                })
    gaps.sort(key=order)
    coverage = round(100 * (checks - len(gaps)) / checks) if checks else None
    return {"coverage": coverage, "checks": checks, "gaps": gaps}
