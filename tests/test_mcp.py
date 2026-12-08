#!/usr/bin/env python3
"""Stdlib unit tests for frappe_scaffold_mcp.py over stdio JSON-RPC 2.0."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

MCP_SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "mcp" / "frappe_scaffold_mcp.py"


def _run_ndjson(reqs: list[dict]) -> list[dict]:
    payload = "\n".join(json.dumps(r) for r in reqs) + "\n"
    proc = subprocess.run(
        [sys.executable, str(MCP_SCRIPT)],
        input=payload,
        text=True,
        capture_output=True,
        timeout=30,
        check=True,
    )
    return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]


def _run_content_length(reqs: list[dict]) -> list[dict]:
    buf = b""
    for r in reqs:
        body = json.dumps(r).encode("utf-8")
        buf += f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
    proc = subprocess.run(
        [sys.executable, str(MCP_SCRIPT)],
        input=buf,
        capture_output=True,
        timeout=30,
        check=True,
    )
    out = proc.stdout
    msgs: list[dict] = []
    idx = 0
    while idx < len(out):
        hdr_end = out.index(b"\r\n\r\n", idx)
        hdr = out[idx:hdr_end].decode("ascii")
        length = int(hdr.split(":", 1)[1].strip())
        start = hdr_end + 4
        msgs.append(json.loads(out[start : start + length].decode("utf-8")))
        idx = start + length
    return msgs


class TestFrappeScaffoldMCP(unittest.TestCase):
    def test_content_length_initialize_and_tools_list(self) -> None:
        resps = _run_content_length([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ])
        self.assertEqual(len(resps), 2)
        self.assertEqual(resps[0]["result"]["serverInfo"]["name"], "frappe-scaffold-mcp")
        tool_names = [t["name"] for t in resps[1]["result"]["tools"]]
        self.assertEqual(
            tool_names,
            ["scaffold_frappe_app", "create_doctype", "sne_manage", "validate_frappe_app"],
        )

    def test_scaffold_doctype_controller_and_validate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = pathlib.Path(tmp) / "fleet_ops"
            resps = _run_ndjson([
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "scaffold_frappe_app",
                        "arguments": {"app_name": "fleet_ops", "target_dir": tmp, "use_container": False},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "create_doctype",
                        "arguments": {
                            "app_path": str(app_dir),
                            "doctype_name": "Equipment Booking",
                            "fields": [
                                {"fieldname": "equipment_name", "fieldtype": "data", "reqd": 1},
                                {"fieldname": "daily_rate", "fieldtype": "Currency", "reqd": True},
                            ],
                            "controller_code": (
                                "import frappe\n"
                                "from frappe.model.document import Document\n"
                                "from frappe.utils import flt\n\n"
                                "class EquipmentBooking(Document):\n"
                                "    def validate(self):\n"
                                "        if flt(self.daily_rate) <= 0:\n"
                                "            frappe.throw('Invalid rate')\n"
                            ),
                            "autoname": "format:EQB-{YYYY}-{####}",
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "create_doctype",
                        "arguments": {
                            "app_path": str(app_dir),
                            "doctype_name": "Booking Item",
                            "is_child_table": True,
                            "fields": json.dumps([
                                {"fieldname": "item_code", "fieldtype": "Link", "options": "Item", "reqd": 1}
                            ]),
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "validate_frappe_app", "arguments": {"app_path": str(app_dir)}},
                },
            ])
            r1 = json.loads(resps[0]["result"]["content"][0]["text"])
            r2 = json.loads(resps[1]["result"]["content"][0]["text"])
            r3 = json.loads(resps[2]["result"]["content"][0]["text"])
            r4 = json.loads(resps[3]["result"]["content"][0]["text"])

            self.assertTrue(r1["ok"])
            self.assertTrue(r2["ok"] and r2["controller_customized"])
            dt_obj = json.loads(pathlib.Path(r2["files"]["json"]).read_text(encoding="utf-8"))
            self.assertEqual(dt_obj["fields"][0]["fieldtype"], "Data")
            self.assertEqual(dt_obj["fields"][1]["reqd"], 1)
            self.assertEqual(dt_obj["autoname"], "format:EQB-{YYYY}-{####}")

            py_txt = pathlib.Path(r2["files"]["controller"]).read_text(encoding="utf-8")
            self.assertIn("\tdef validate(self):", py_txt)
            self.assertIn("\t\tif flt(self.daily_rate) <= 0:", py_txt)

            self.assertTrue(r3["ok"])
            ct_obj = json.loads(pathlib.Path(r3["files"]["json"]).read_text(encoding="utf-8"))
            self.assertEqual(ct_obj["istable"], 1)
            self.assertEqual(ct_obj["permissions"], [])

            self.assertTrue(r4["ok"])
            self.assertEqual(r4["doctype_jsons_checked"], 2)
            self.assertEqual(r4["errors"], [])

    def test_rejects_invalid_fieldtypes_missing_link_options_and_test_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = pathlib.Path(tmp) / "fleet_ops"
            resps = _run_ndjson([
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "scaffold_frappe_app",
                        "arguments": {"app_name": "fleet_ops", "target_dir": tmp, "use_container": False},
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "create_doctype",
                        "arguments": {
                            "app_path": str(app_dir),
                            "doctype_name": "Bad Field",
                            "fields": [{"fieldname": "x", "fieldtype": "Varchar"}],
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "create_doctype",
                        "arguments": {
                            "app_path": str(app_dir),
                            "doctype_name": "Bad Link",
                            "fields": [{"fieldname": "customer", "fieldtype": "Link"}],
                        },
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "create_doctype",
                        "arguments": {
                            "app_path": str(app_dir),
                            "doctype_name": "Good Doc",
                            "fields": [{"fieldname": "title", "fieldtype": "Data"}],
                            "test_code": "import frappe\nfrappe.db.commit()\n",
                        },
                    },
                },
            ])
            self.assertTrue(resps[1]["result"]["isError"])
            self.assertIn("Invalid fieldtype", resps[1]["result"]["content"][0]["text"])
            self.assertTrue(resps[2]["result"]["isError"])
            self.assertIn("requires 'options'", resps[2]["result"]["content"][0]["text"])
            self.assertTrue(resps[3]["result"]["isError"])
            self.assertIn("db.commit()", resps[3]["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
