#!/usr/bin/env python3
"""
DATA INSIGHT AI — n8n workflow builder.

Emits four importable workflow files into n8n/:

    n8n/01_main_orchestrator.json      (main workflow + webhook + error handling)
    n8n/02_data_query_agent.json       (sub-workflow, called with Execute Workflow)
    n8n/03_analysis_agent.json         (sub-workflow)
    n8n/04_reporting_agent.json        (sub-workflow)
    n8n/05_error_handler.json          (Error Trigger workflow)

Why a generator instead of hand-written JSON?
  * every connection is verified while building (no dangling node names);
  * node ids are deterministic (stable diffs / re-import);
  * positions are laid out automatically so the canvas is readable;
  * the same JS logic can be syntax-checked with `node --check`.

Run:  python3 scripts/build_n8n_workflows.py
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
OUT_DIR = BASE / "n8n"

NAMESPACE = uuid.UUID("6f9619ff-8b86-d011-b42d-00c04fc964ff")

PG_CRED = {"postgres": {"id": "POSTGRES_READONLY_CRED_ID", "name": "Postgres - Analytics Read-Only"}}
GEMINI_CRED = {"httpHeaderAuth": {"id": "GEMINI_API_KEY_CRED_ID", "name": "Gemini API Key (x-goog-api-key)"}}

GEMINI_URL = (
    "=https://generativelanguage.googleapis.com/v1beta/models/"
    "{{ $env.GEMINI_MODEL || 'gemini-2.5-flash' }}:generateContent"
)


class Workflow:
    def __init__(self, name: str, *, is_sub: bool = False):
        self.name = name
        self.is_sub = is_sub
        self.nodes: list[dict] = []
        self.connections: dict[str, dict] = {}

    # ------------------------------------------------------------------ nodes
    def add(self, name, node_type, type_version, parameters, position, *,
            notes="", credentials=None, extra=None):
        node = {
            "parameters": parameters,
            "id": str(uuid.uuid5(NAMESPACE, f"{self.name}:{name}")),
            "name": name,
            "type": node_type,
            "typeVersion": type_version,
            "position": list(position),
        }
        if credentials:
            node["credentials"] = credentials
        if notes:
            node["notes"] = notes
            node["notesInFlow"] = False
        if extra:
            node.update(extra)
        self.nodes.append(node)
        return name

    def link(self, source, target, source_output=0, target_input=0):
        """Connect source -> target. source_output = branch index (0/1 for IF)."""
        self.connections.setdefault(source, {"main": []})
        main = self.connections[source]["main"]
        while len(main) <= source_output:
            main.append([])
        main[source_output].append({"node": target, "type": "main", "index": target_input})

    # ---------------------------------------------------------------- output
    def payload(self):
        names = {n["name"] for n in self.nodes}
        for src, conn in self.connections.items():
            if src not in names:
                raise ValueError(f"{self.name}: connection from unknown node '{src}'")
            for branch in conn["main"]:
                for link in branch:
                    if link["node"] not in names:
                        raise ValueError(
                            f"{self.name}: '{src}' points to unknown node '{link['node']}'"
                        )
        return {
            "name": self.name,
            "nodes": self.nodes,
            "connections": self.connections,
            "active": False,
            "settings": {"executionOrder": "v1", "saveManualExecutions": True},
            "pinData": {},
            "versionId": str(uuid.uuid5(NAMESPACE, f"{self.name}:version")),
            "meta": {"instanceId": "data-insight-ai"},
            "tags": [],
        }


# ---------------------------------------------------------------------------
# tiny helpers
# ---------------------------------------------------------------------------
def code(js: str) -> dict:
    return {"jsCode": js.strip("\n")}


def pg_query(query: str, *, always_output_data=False) -> dict:
    params = {"operation": "executeQuery", "query": query, "options": {}}
    if always_output_data:
        params["options"]["queryReplacement"] = ""
    return params


def http_gemini(*, prompt: str, temperature: float = 0.15, max_tokens: int = 2048,
                mime_json: bool = True) -> dict:
    generation = {"temperature": temperature, "maxOutputTokens": max_tokens}
    if mime_json:
        generation["responseMimeType"] = "application/json"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": generation,
    }
    return {
        "method": "POST",
        "url": GEMINI_URL,
        "authentication": "genericCredentialType",
        "genericAuthType": "httpHeaderAuth",
        "sendBody": True,
        "specifyBody": "json",
        "jsonBody": "={{ " + json.dumps(body, ensure_ascii=False) + " }}",
        "options": {"timeout": 60000, "retry": {"retry": {"maxTries": 2, "waitBetweenTries": 1500}}},
    }


def if_condition(left: str, operator: str = "true", right: str = "") -> dict:
    return {
        "conditions": {
            "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose"},
            "conditions": [
                {
                    "id": str(uuid.uuid5(NAMESPACE, f"cond:{left}:{operator}")),
                    "leftValue": left,
                    "rightValue": right,
                    "operator": {"type": "boolean", "operation": operator}
                    if operator in {"true", "false"}
                    else {"type": "string", "operation": operator},
                }
            ],
            "combinator": "and",
        },
        "options": {},
    }


def execute_workflow(workflow_name: str, mapping: dict) -> dict:
    return {
        "source": "database",
        "workflowId": {
            "__rl": True,
            "value": "<<REPLACE_WITH_WORKFLOW_ID>>",
            "mode": "list",
            "cachedResultName": workflow_name,
        },
        "workflowInputs": {
            "mappingMode": "defineBelow",
            "value": mapping,
            "matchingColumns": [],
            "schema": [],
        },
        "options": {"waitForSubWorkflow": True},
    }


def respond(body_expr: str, *, code: int = 200) -> dict:
    return {
        "respondWith": "json",
        "responseBody": body_expr,
        "options": {"responseCode": code, "responseHeaders": {"entries": [
            {"name": "Content-Type", "value": "application/json"},
            {"name": "Cache-Control", "value": "no-store"},
        ]}},
    }
