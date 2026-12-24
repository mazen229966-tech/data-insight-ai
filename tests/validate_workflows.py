#!/usr/bin/env python3
"""
DATA INSIGHT AI — n8n workflow validator.

Checks everything that can be verified without a running n8n instance:

  1. every file is valid JSON and has the required top-level keys;
  2. node names / ids are unique and every node has type, typeVersion, position;
  3. every connection points to an existing node (no dangling links);
  4. every non-trigger node is reachable from a trigger (no decorative nodes);
  5. every `jsCode` block in a Code node is syntactically valid JavaScript
     (checked with `node --check`);
  6. sub-workflows called with Execute Workflow exist in n8n/.

It also writes docs/WORKFLOW_NODES.md — the per-node explanation table that can
be handed to the evaluation committee.

Run:  python3 tests/validate_workflows.py
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
N8N_DIR = BASE / "n8n"
DOC = BASE / "docs" / "WORKFLOW_NODES.md"

REQUIRED_KEYS = {"name", "nodes", "connections"}
TRIGGERS = {
    "n8n-nodes-base.webhook",
    "n8n-nodes-base.executeWorkflowTrigger",
    "n8n-nodes-base.errorTrigger",
    "n8n-nodes-base.scheduleTrigger",
}

NODE_TYPE_AR = {
    "n8n-nodes-base.webhook": "Webhook — نقطة استقبال الطلب",
    "n8n-nodes-base.code": "Code (JavaScript) — منطق تنفيذي",
    "n8n-nodes-base.if": "IF — تفريع شرطي",
    "n8n-nodes-base.switch": "Switch — توجيه متعدد المسارات",
    "n8n-nodes-base.set": "Set — تجهيز حقول",
    "n8n-nodes-base.merge": "Merge — دمج المسارات",
    "n8n-nodes-base.httpRequest": "HTTP Request — نداء Gemini API",
    "n8n-nodes-base.postgres": "Postgres — استعلام قاعدة البيانات",
    "n8n-nodes-base.respondToWebhook": "Respond to Webhook — إرجاع النتيجة",
    "n8n-nodes-base.executeWorkflow": "Execute Workflow — نداء وكيل فرعي",
    "n8n-nodes-base.executeWorkflowTrigger": "Execute Workflow Trigger — مدخل الوكيل",
    "n8n-nodes-base.errorTrigger": "Error Trigger — معالج الأخطاء",
}


def check(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    problems: list[str] = []

    for key in REQUIRED_KEYS:
        if key not in data:
            problems.append(f"missing top-level key: {key}")

    nodes = data.get("nodes", [])
    names = [n.get("name") for n in nodes]
    ids = [n.get("id") for n in nodes]
    if len(set(names)) != len(names):
        problems.append("duplicate node names")
    if len(set(ids)) != len(ids):
        problems.append("duplicate node ids")

    for n in nodes:
        for field in ("name", "type", "typeVersion", "position", "id"):
            if field not in n:
                problems.append(f"node '{n.get('name')}' missing {field}")
        if not isinstance(n.get("typeVersion"), (int, float)):
            problems.append(f"node '{n.get('name')}' has a non-numeric typeVersion")

    connections = data.get("connections", {})
    targets = set()
    for src, conn in connections.items():
        if src not in names:
            problems.append(f"connection from unknown node '{src}'")
        for branch in conn.get("main", []):
            for link in branch:
                targets.add(link["node"])
                if link["node"] not in names:
                    problems.append(f"'{src}' → unknown node '{link['node']}'")

    triggers = [n["name"] for n in nodes if n["type"] in TRIGGERS]
    if not triggers:
        problems.append("no trigger node")

    # reachability
    graph: dict[str, set[str]] = {}
    for src, conn in connections.items():
        for branch in conn.get("main", []):
            for link in branch:
                graph.setdefault(src, set()).add(link["node"])
    seen: set[str] = set()
    stack = list(triggers)
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(graph.get(cur, ()))
    unreachable = [n for n in names if n not in seen]
    if unreachable:
        problems.append("unreachable (decorative) nodes: " + ", ".join(unreachable))

    # JS syntax of Code nodes
    js_checked = 0
    for n in nodes:
        if n["type"] != "n8n-nodes-base.code":
            continue
        js = (n.get("parameters") or {}).get("jsCode", "")
        if not js.strip():
            problems.append(f"Code node '{n['name']}' has no jsCode")
            continue
        # n8n-specific globals must not break the syntax check
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as fh:
            fh.write("(async () => {\n" + js + "\n})();\n")
            tmp = fh.name
        proc = subprocess.run(["node", "--check", tmp], capture_output=True, text=True)
        Path(tmp).unlink(missing_ok=True)
        js_checked += 1
        if proc.returncode != 0:
            problems.append(f"JS syntax error in '{n['name']}': {proc.stderr.strip().splitlines()[:3]}")

    # sub-workflow references exist
    for n in nodes:
        if n["type"] != "n8n-nodes-base.executeWorkflow":
            continue
        cached = ((n.get("parameters") or {}).get("workflowId") or {}).get("cachedResultName")
        if cached and not any(
            json.loads(p.read_text(encoding="utf-8")).get("name") == cached
            for p in N8N_DIR.glob("*.json")
        ):
            problems.append(f"'{n['name']}' references missing workflow: {cached}")

    return {
        "file": path.name,
        "name": data.get("name"),
        "nodes": nodes,
        "connections": connections,
        "problems": problems,
        "js_checked": js_checked,
        "trigger": triggers[0] if triggers else "—",
    }


def write_doc(reports: list[dict]) -> None:
    lines = [
        "# n8n Workflow Node Inventory / جرد عقد n8n",
        "",
        "This file is generated by `tests/validate_workflows.py` — it documents every node,",
        "its type and its role, so each node can be explained during the evaluation.",
        "",
        "| Workflow | Nodes | Connections | Trigger |",
        "| --- | --- | --- | --- |",
    ]
    total = 0
    for r in reports:
        total += len(r["nodes"])
        lines.append(f"| `{r['name']}` ({r['file']}) | {len(r['nodes'])} | {sum(len(b) for c in r['connections'].values() for b in c['main'])} | `{r['trigger']}` |")
    lines += ["", f"**Total: {total} nodes** across {len(reports)} workflows.", ""]

    for r in reports:
        lines += [f"## {r['name']}", "", f"File: `n8n/{r['file']}`", "",
                  "| # | Node | Type | Role |", "| --- | --- | --- | --- |"]
        for i, n in enumerate(r["nodes"], start=1):
            role = NODE_TYPE_AR.get(n["type"], n["type"])
            note = (n.get("notes") or "").replace("|", "\\|")
            lines.append(f"| {i} | `{n['name']}` | {n['type'].replace('n8n-nodes-base.', '')} | {note or role} |")
        lines.append("")
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    files = sorted(N8N_DIR.glob("*.json"))
    if not files:
        sys.exit("No workflow JSON files found in n8n/")

    reports = [check(p) for p in files]
    failures = 0
    total_nodes = 0

    print(f"{'workflow':38s} {'nodes':>5s} {'conns':>6s} {'js':>3s}  status")
    print("-" * 74)
    for r in reports:
        conns = sum(len(b) for c in r["connections"].values() for b in c["main"])
        status = "OK" if not r["problems"] else f"{len(r['problems'])} problem(s)"
        print(f"{r['file']:38s} {len(r['nodes']):5d} {conns:6d} {r['js_checked']:3d}  {status}")
        total_nodes += len(r["nodes"])
        for p in r["problems"]:
            failures += 1
            print("    ! " + p)
    print("-" * 74)
    print(f"TOTAL nodes: {total_nodes} (requirement: at least 35 connected nodes)")

    write_doc(reports)
    print(f"node inventory written to {DOC.relative_to(BASE)}")

    sub = [r for r in reports if "Agent" in (r["name"] or "")]
    print(f"specialised agent workflows: {len(sub)}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
