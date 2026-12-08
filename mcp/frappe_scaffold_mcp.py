#!/usr/bin/env python3
"""Zero-dependency local MCP server (JSON-RPC 2.0 over stdio) for Frappe v16 / ERPNext
app & DocType scaffolding, Frappista SNE lifecycle management, and static validation.

Designed to pair with Vyogo-Coder Mini (3B) and Vyogo-Coder 24B inside OpenCode,
Cline, Roo Code, Zed, or Claude Code so small models never hand-write boilerplate
DocType JSON, hang on interactive `bench new-app` stdin, or guess `podman` commands.
"""
from __future__ import annotations

import ast
import datetime
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from typing import Any

SERVER_INFO = {"name": "frappe-scaffold-mcp", "version": "1.0.0"}
PROTOCOL_VERSION = "2024-11-05"

VALID_FIELDTYPES = frozenset({
    "Attach", "Attach Image", "Autocomplete", "Barcode", "Button", "Check", "Code",
    "Color", "Column Break", "Currency", "Data", "Date", "Datetime", "Duration",
    "Dynamic Link", "Float", "Fold", "Geolocation", "Heading", "HTML", "HTML Editor",
    "Icon", "Image", "Int", "JSON", "Link", "Long Text", "Markdown Editor",
    "Password", "Percent", "Phone", "Rating", "Read Only", "Section Break",
    "Select", "Signature", "Small Text", "Tab Break", "Table", "Table MultiSelect",
    "Text", "Text Editor", "Time",
})
VALID_FIELDTYPES_CI = {ft.lower(): ft for ft in VALID_FIELDTYPES}

VALID_LICENSES = frozenset({
    "agpl-3.0", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "bsl-1.0",
    "cc0-1.0", "epl-2.0", "gpl-2.0", "gpl-3.0", "lgpl-2.1", "mit",
    "mpl-2.0", "unlicense",
})

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "scaffold_frappe_app",
        "description": (
            "Create a new Frappe v16 custom app cleanly without interactive stdin hangs. "
            "Uses Podman + Frappista SNE `bench new-app --no-git` non-interactively (or pure-Python "
            "Frappe v16 scaffold if `use_container` is false or the image is unavailable)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string", "description": "Snake-case app name (e.g. fleet_ops, gym_ops)"},
                "app_title": {"type": "string", "description": "Human-readable title (e.g. Fleet Ops)"},
                "description": {"type": "string", "description": "Short app description"},
                "publisher": {"type": "string", "description": "Publisher name (default: Vyogo)"},
                "email": {"type": "string", "description": "Publisher email (default: dev@vyogo.tech)"},
                "license": {"type": "string", "description": "Lowercase SPDX license (default: mit)"},
                "target_dir": {"type": "string", "description": "Parent directory where <app_name>/ is created (default: current workspace)"},
                "use_container": {"type": "boolean", "description": "Run bench new-app inside Frappista SNE container via podman (default: true)"},
                "image": {"type": "string", "description": "SNE image tag (default: docker.io/vyogo/erpnext:sne-version-16)"},
            },
            "required": ["app_name"],
        },
    },
    {
        "name": "create_doctype",
        "description": (
            "Deterministically scaffold a valid Frappe v16 DocType (<slug>.json, tab-indented <slug>.py "
            "Document controller, tab-indented test_<slug>.py IntegrationTestCase, and __init__.py). "
            "Validates all fieldtypes and JSON schema automatically."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app_path": {"type": "string", "description": "Path to the Frappe app root directory (e.g. ./fleet_ops or fleet_ops)"},
                "doctype_name": {"type": "string", "description": "Title Case DocType name (e.g. Equipment Booking)"},
                "module_name": {"type": "string", "description": "Module name (optional; defaults to modules.txt or App Title)"},
                "fields": {
                    "type": "array",
                    "description": "List of DocType field definitions",
                    "items": {
                        "type": "object",
                        "properties": {
                            "fieldname": {"type": "string"},
                            "label": {"type": "string"},
                            "fieldtype": {"type": "string"},
                            "reqd": {"type": "integer"},
                            "options": {"type": "string"},
                            "default": {"type": "string"},
                            "in_list_view": {"type": "integer"},
                            "read_only": {"type": "integer"},
                        },
                        "required": ["fieldname", "fieldtype"],
                    },
                },
                "is_submittable": {"type": "boolean", "description": "Enable submit/cancel workflow (default: false)"},
                "is_child_table": {"type": "boolean", "description": "Mark DocType as a child table (istable=1, default: false)"},
                "autoname": {"type": "string", "description": "Optional autoname rule (e.g. format:EQB-{YYYY}-{####})"},
                "controller_code": {"type": "string", "description": "Optional complete Python code for <slug>.py (overrides default stub; AST-verified and tab-indented automatically)"},
                "test_code": {"type": "string", "description": "Optional complete Python code for test_<slug>.py (IntegrationTestCase, no frappe.db.commit(); AST-verified)"},
                "roles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Roles granted read/write/create/delete permissions (default: ['System Manager'])",
                },
            },
            "required": ["app_path", "doctype_name", "fields"],
        },
    },
    {
        "name": "sne_manage",
        "description": (
            "Manage a local Frappista SNE Podman container (`status`, `start`, `install_app`, "
            "`migrate`, `run_tests`, `stop`). Never guesses container names or runs exec before ready."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["status", "start", "install_app", "migrate", "run_tests", "stop"],
                    "description": "Container lifecycle or bench action to perform",
                },
                "app_path": {"type": "string", "description": "Host path to app folder (for `start`)"},
                "app_name": {"type": "string", "description": "Frappe app snake_case name (for `start`, `install_app`, `run_tests`)"},
                "container_name": {"type": "string", "description": "Podman container name (default: frappe-dev)"},
                "image": {"type": "string", "description": "SNE image (default: docker.io/vyogo/erpnext:sne-version-16)"},
                "port": {"type": "integer", "description": "Host HTTP port (default: 8000)"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "validate_frappe_app",
        "description": (
            "Validate a Frappe v16 app directory: verifies all DocType JSON schemas & fieldtypes, "
            "AST-parses all Python files, and checks test files for forbidden frappe.db.commit()."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app_path": {"type": "string", "description": "Path to the Frappe app root directory"},
            },
            "required": ["app_path"],
        },
    },
]


def _slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", name.strip()).strip("_").lower()
    if not s or not re.match(r"^[a-z][a-z0-9_]*$", s):
        raise ValueError(f"Invalid identifier '{name}' (must start with a letter and contain letters/digits/underscores)")
    return s


def _class_name(doctype_name: str) -> str:
    parts = re.findall(r"[A-Za-z0-9]+", doctype_name)
    if not parts:
        raise ValueError(f"Cannot derive Python class name from '{doctype_name}'")
    return "".join(p[:1].upper() + p[1:] for p in parts)


def _title_from_slug(slug: str) -> str:
    return " ".join(w.capitalize() for w in slug.split("_") if w)


def _normalize_frappe_tabs(code: str) -> str:
    """Convert leading 4-space indentation to Frappe tab indentation while preserving content."""
    out_lines: list[str] = []
    for line in code.replace("\r\n", "\n").splitlines():
        m = re.match(r"^( +)(.*)$", line)
        if m and "\t" not in m.group(1):
            spaces = len(m.group(1))
            tabs, rem = divmod(spaces, 4)
            out_lines.append("\t" * tabs + " " * rem + m.group(2))
        else:
            out_lines.append(line)
    return "\n".join(out_lines).rstrip() + "\n"


def _selinux_enforcing() -> bool:
    p = pathlib.Path("/sys/fs/selinux/enforce")
    try:
        return p.is_file() and p.read_text().strip() == "1"
    except Exception:
        return False


def _write_pure_python_app_skeleton(
    app_dir: pathlib.Path,
    app_name: str,
    app_title: str,
    description: str,
    publisher: str,
    email: str,
    lic: str,
) -> list[str]:
    """Fallback clean Frappe v16 app structure when Podman/SNE image is unavailable."""
    pkg = app_dir / app_name
    mod = pkg / app_name
    for d in (pkg, mod, mod / "doctype", pkg / "public" / "js", pkg / "public" / "css", pkg / "templates"):
        d.mkdir(parents=True, exist_ok=True)

    files: dict[pathlib.Path, str] = {
        app_dir / "pyproject.toml": (
            f'[project]\nname = "{app_name}"\nauthors = [\n    {{ name = "{publisher}", email = "{email}" }}\n]\n'
            f'description = "{description}"\nrequires-python = ">=3.10"\nreadme = "README.md"\ndynamic = ["version"]\n\n'
            f'[build-system]\nrequires = ["flit_core >=3.4,<4"]\nbuild-backend = "flit_core.buildapi"\n'
        ),
        app_dir / "README.md": f"# {app_title}\n\n{description}\n\nLicense: {lic}\n",
        app_dir / "license.txt": f"License: {lic}\n",
        pkg / "__init__.py": '__version__ = "0.0.1"\n',
        pkg / "modules.txt": f"{app_title}\n",
        pkg / "patches.txt": "[pre_model_sync]\n\n[post_model_sync]\n",
        pkg / "hooks.py": (
            f'app_name = "{app_name}"\n'
            f'app_title = "{app_title}"\n'
            f'app_publisher = "{publisher}"\n'
            f'app_description = "{description}"\n'
            f'app_email = "{email}"\n'
            f'app_license = "{lic}"\n\n'
            f"doc_events = {{}}\n"
            f"scheduler_events = {{}}\n"
        ),
        mod / "__init__.py": "",
        mod / "doctype" / "__init__.py": "",
    }
    created: list[str] = []
    for path, content in files.items():
        if not path.exists():
            path.write_text(content, encoding="utf-8")
            created.append(str(path))
    return created


def tool_scaffold_frappe_app(args: dict[str, Any]) -> dict[str, Any]:
    app_name = _slug(str(args["app_name"]))
    app_title = str(args.get("app_title") or _title_from_slug(app_name)).strip()
    description = str(args.get("description") or f"{app_title} Frappe v16 application").strip()
    publisher = str(args.get("publisher") or "Vyogo").strip()
    email = str(args.get("email") or "dev@vyogo.tech").strip()
    lic = str(args.get("license") or "mit").strip().lower()
    if lic not in VALID_LICENSES:
        lic = "mit"
    target_dir = pathlib.Path(str(args.get("target_dir") or ".")).expanduser().resolve()
    app_dir = target_dir / app_name
    app_dir.mkdir(parents=True, exist_ok=True)

    use_container = bool(args.get("use_container", True))
    image = str(args.get("image") or "docker.io/vyogo/erpnext:sne-version-16").strip()
    podman = shutil.which("podman")

    if use_container and podman:
        # Check if image exists locally first so we don't unexpectedly spend minutes pulling unless present
        img_chk = subprocess.run([podman, "image", "exists", image], capture_output=True)
        if img_chk.returncode == 0:
            # Pipe bench stdout->stderr and stream the scaffolded app back as a tar on stdout.
            # This avoids host UID / SELinux bind-mount permission mismatches on Fedora/macOS/Linux.
            stdin_payload = f"{app_title}\n{description}\n{publisher}\n{email}\n{lic}\nn\n\n".encode("utf-8")
            cmd = [
                podman, "run", "--rm", "-i",
                "--entrypoint", "bash",
                image,
                "-c",
                (
                    f"cd /home/frappe/frappe-bench && "
                    f"bench new-app --no-git {app_name} 1>&2 && "
                    f"tar --exclude='__pycache__' --exclude='*.pyc' -C /home/frappe/frappe-bench/apps/{app_name} -cf - ."
                ),
            ]
            res = subprocess.run(cmd, input=stdin_payload, capture_output=True, timeout=180)
            if res.returncode == 0 and res.stdout:
                try:
                    with tarfile.open(fileobj=io.BytesIO(res.stdout), mode="r:") as tf:
                        for member in tf.getmembers():
                            target = (app_dir / member.name).resolve()
                            if not str(target).startswith(str(app_dir.resolve())):
                                raise ValueError(f"Unsafe tar member path: {member.name}")
                        if sys.version_info >= (3, 12):
                            tf.extractall(path=app_dir, filter="data")
                        else:
                            tf.extractall(path=app_dir)
                except Exception as exc:
                    res_err = f"tar extract error: {exc}"
                else:
                    if (app_dir / app_name / "hooks.py").is_file():
                        return {
                            "ok": True,
                            "method": "podman_sne_bench_new_app",
                            "app_name": app_name,
                            "app_title": app_title,
                            "app_path": str(app_dir),
                            "hooks_py": str(app_dir / app_name / "hooks.py"),
                            "modules_txt": str(app_dir / app_name / "modules.txt"),
                            "next_step": "Call create_doctype to add DocTypes, then edit validate() in the generated .py controller.",
                        }
                    res_err = "hooks.py missing after bench new-app tar extract"
            else:
                res_err = res.stderr.decode("utf-8", errors="replace")[-300:]
            # Fallback if image had an unexpected issue; include stderr for transparency
            created = _write_pure_python_app_skeleton(app_dir, app_name, app_title, description, publisher, email, lic)
            return {
                "ok": True,
                "method": "pure_python_fallback",
                "container_note": res_err,
                "app_name": app_name,
                "app_title": app_title,
                "app_path": str(app_dir),
                "files_created": created,
                "next_step": "Call create_doctype to add DocTypes, then edit validate() in the generated .py controller.",
            }

    created = _write_pure_python_app_skeleton(app_dir, app_name, app_title, description, publisher, email, lic)
    return {
        "ok": True,
        "method": "pure_python_v16_scaffold",
        "app_name": app_name,
        "app_title": app_title,
        "app_path": str(app_dir),
        "files_created": created,
        "next_step": "Call create_doctype to add DocTypes, then edit validate() in the generated .py controller.",
    }


def tool_create_doctype(args: dict[str, Any]) -> dict[str, Any]:
    app_path = pathlib.Path(str(args["app_path"])).expanduser().resolve()
    doctype_name = str(args["doctype_name"]).strip()
    if not doctype_name:
        raise ValueError("doctype_name cannot be empty")
    dt_slug = _slug(doctype_name)
    cls_name = _class_name(doctype_name)

    # Locate Python package dir (<app_path>/<pkg_name> containing hooks.py or modules.txt, or infer from app_path.name)
    pkg_dir: pathlib.Path | None = None
    if (app_path / "hooks.py").is_file() or (app_path / "modules.txt").is_file():
        pkg_dir = app_path
    else:
        for cand in sorted(app_path.iterdir()) if app_path.is_dir() else []:
            if cand.is_dir() and ((cand / "hooks.py").is_file() or (cand / "modules.txt").is_file()):
                pkg_dir = cand
                break
    if pkg_dir is None:
        pkg_name = _slug(app_path.name)
        pkg_dir = app_path / pkg_name
        pkg_dir.mkdir(parents=True, exist_ok=True)
        if not (pkg_dir / "__init__.py").exists():
            (pkg_dir / "__init__.py").write_text('__version__ = "0.0.1"\n', encoding="utf-8")

    # Determine module_name
    modules_file = pkg_dir / "modules.txt"
    module_name = str(args.get("module_name") or "").strip()
    if not module_name:
        if modules_file.is_file():
            existing_mods = [ln.strip() for ln in modules_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if existing_mods:
                module_name = existing_mods[0]
        if not module_name:
            module_name = _title_from_slug(pkg_dir.name)
    mod_slug = _slug(module_name)

    # Ensure module is registered in modules.txt
    existing_lines = [ln.strip() for ln in modules_file.read_text(encoding="utf-8").splitlines() if ln.strip()] if modules_file.is_file() else []
    if module_name not in existing_lines:
        existing_lines.append(module_name)
        modules_file.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")

    # Validate fields strictly (also accept JSON-encoded list if a small model stringified it)
    raw_fields = args.get("fields") or []
    if isinstance(raw_fields, str):
        try:
            raw_fields = json.loads(raw_fields)
        except Exception as exc:
            raise ValueError(f"fields string is not valid JSON: {exc}") from exc
    if not isinstance(raw_fields, list) or not raw_fields:
        raise ValueError("fields must be a non-empty list of field objects")

    clean_fields: list[dict[str, Any]] = []
    field_order: list[str] = []
    seen_names: set[str] = set()
    for idx, f in enumerate(raw_fields):
        if not isinstance(f, dict):
            raise ValueError(f"fields[{idx}] must be an object")
        fname = _slug(str(f["fieldname"]))
        if fname in seen_names:
            raise ValueError(f"Duplicate fieldname '{fname}'")
        seen_names.add(fname)
        raw_ftype = str(f["fieldtype"]).strip()
        ftype = VALID_FIELDTYPES_CI.get(raw_ftype.lower())
        if not ftype:
            raise ValueError(f"Invalid fieldtype '{raw_ftype}' on field '{fname}'. Valid: {sorted(VALID_FIELDTYPES)}")
        if ftype in ("Link", "Table", "Table MultiSelect") and not str(f.get("options") or "").strip():
            raise ValueError(f"Field '{fname}' of type '{ftype}' requires 'options' (target DocType name)")
        label = str(f.get("label") or _title_from_slug(fname)).strip()
        fobj: dict[str, Any] = {
            "fieldname": fname,
            "fieldtype": ftype,
            "label": label,
        }
        if f.get("reqd"):
            fobj["reqd"] = 1
        if f.get("options"):
            fobj["options"] = str(f["options"])
        if f.get("default") not in (None, ""):
            fobj["default"] = str(f["default"])
        if f.get("in_list_view"):
            fobj["in_list_view"] = 1
        if f.get("read_only"):
            fobj["read_only"] = 1
        clean_fields.append(fobj)
        field_order.append(fname)

    is_child_table = bool(args.get("is_child_table", False))
    is_submittable = False if is_child_table else bool(args.get("is_submittable", False))
    autoname = str(args.get("autoname") or "").strip()
    roles = [] if is_child_table else (args.get("roles") or ["System Manager"])
    if not is_child_table and (not isinstance(roles, list) or not roles):
        roles = ["System Manager"]

    permissions: list[dict[str, Any]] = []
    for role in roles:
        perm: dict[str, Any] = {
            "role": str(role),
            "read": 1,
            "write": 1,
            "create": 1,
            "delete": 1,
            "email": 1,
            "export": 1,
            "print": 1,
            "report": 1,
            "share": 1,
        }
        if is_submittable:
            perm["submit"] = 1
            perm["cancel"] = 1
            perm["amend"] = 1
        permissions.append(perm)

    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S.000000")
    dt_json: dict[str, Any] = {
        "actions": [],
        "creation": now_str,
        "doctype": "DocType",
        "editable_grid": 1,
        "engine": "InnoDB",
        "field_order": field_order,
        "fields": clean_fields,
        "index_web_pages_for_search": 0 if is_child_table else 1,
        "is_submittable": 1 if is_submittable else 0,
        "istable": 1 if is_child_table else 0,
        "links": [],
        "modified": now_str,
        "modified_by": "Administrator",
        "module": module_name,
        "name": doctype_name,
        "owner": "Administrator",
        "permissions": permissions,
        "sort_field": "creation",
        "sort_order": "DESC",
        "states": [],
    }
    if autoname:
        dt_json["autoname"] = autoname

    dt_dir = pkg_dir / mod_slug / "doctype" / dt_slug
    for d in (pkg_dir / mod_slug, pkg_dir / mod_slug / "doctype", dt_dir):
        d.mkdir(parents=True, exist_ok=True)
        init_p = d / "__init__.py"
        if not init_p.exists():
            init_p.write_text("", encoding="utf-8")

    p_json = dt_dir / f"{dt_slug}.json"
    p_py = dt_dir / f"{dt_slug}.py"
    p_test = dt_dir / f"test_{dt_slug}.py"

    json_txt = json.dumps(dt_json, indent=1, ensure_ascii=False) + "\n"
    json.loads(json_txt)  # self-verify

    custom_py = str(args.get("controller_code") or "").strip()
    if custom_py:
        py_txt = _normalize_frappe_tabs(custom_py)
    else:
        py_txt = (
            "import frappe\n"
            "from frappe.model.document import Document\n\n\n"
            f"class {cls_name}(Document):\n"
            "\tdef validate(self):\n"
            "\t\tpass\n"
        )

    custom_test = str(args.get("test_code") or "").strip()
    if custom_test:
        if "db.commit(" in custom_test:
            raise ValueError("test_code must not call frappe.db.commit() inside tests")
        test_txt = _normalize_frappe_tabs(custom_test)
    else:
        test_txt = (
            "import frappe\n"
            "from frappe.tests import IntegrationTestCase\n\n\n"
            f"class Test{cls_name}(IntegrationTestCase):\n"
            "\tpass\n"
        )
    try:
        ast.parse(py_txt)
    except SyntaxError as exc:
        raise ValueError(f"controller_code has a Python SyntaxError: {exc}") from exc
    try:
        ast.parse(test_txt)
    except SyntaxError as exc:
        raise ValueError(f"test_code has a Python SyntaxError: {exc}") from exc

    p_json.write_text(json_txt, encoding="utf-8")
    p_py.write_text(py_txt, encoding="utf-8")
    p_test.write_text(test_txt, encoding="utf-8")

    return {
        "ok": True,
        "doctype_name": doctype_name,
        "module_name": module_name,
        "class_name": cls_name,
        "files": {
            "json": str(p_json),
            "controller": str(p_py),
            "test": str(p_test),
            "init": str(dt_dir / "__init__.py"),
        },
        "field_count": len(clean_fields),
        "controller_customized": bool(custom_py),
        "next_step": (
            f"Run vyogo_validate_frappe_app(app_path='{app_path}') to verify the app."
            if custom_py
            else f"Write the complete updated controller to {p_py} using `write` (filePath + content), then run vyogo_validate_frappe_app."
        ),
    }


def tool_sne_manage(args: dict[str, Any]) -> dict[str, Any]:
    podman = shutil.which("podman")
    if not podman:
        return {"ok": False, "error": "podman is not installed on this host"}

    action = str(args["action"]).strip()
    cname = str(args.get("container_name") or "frappe-dev").strip()
    image = str(args.get("image") or "docker.io/vyogo/erpnext:sne-version-16").strip()
    port = int(args.get("port") or 8000)

    if action == "status":
        r = subprocess.run([podman, "ps", "-a", "--format", "json"], text=True, capture_output=True, timeout=30)
        return {"ok": r.returncode == 0, "containers": json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else [], "stderr": r.stderr}

    if action == "stop":
        r = subprocess.run([podman, "rm", "-f", cname], text=True, capture_output=True, timeout=30)
        return {"ok": r.returncode == 0, "container": cname, "stdout": r.stdout.strip(), "stderr": r.stderr.strip()}

    if action == "start":
        app_path = str(args.get("app_path") or "").strip()
        app_name = str(args.get("app_name") or "").strip()
        subprocess.run([podman, "rm", "-f", cname], capture_output=True, timeout=30)
        cmd = [podman, "run", "-d", "--name", cname, "-p", f"{port}:8000"]
        if app_path:
            ap = pathlib.Path(app_path).expanduser().resolve()
            an = _slug(app_name or ap.name)
            vol_opt = ":Z" if _selinux_enforcing() else ""
            cmd.extend(["-v", f"{ap}:/home/frappe/frappe-bench/apps/{an}{vol_opt}"])
        cmd.append(image)
        r = subprocess.run(cmd, text=True, capture_output=True, timeout=180)
        if r.returncode != 0:
            return {"ok": False, "error": r.stderr.strip() or r.stdout.strip()}

        # Wait until Frappe site responds on /api/method/ping (up to 90s)
        ready = False
        t0 = time.time()
        while time.time() - t0 < 90:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/method/ping", timeout=3) as resp:
                    if resp.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(2)
        return {
            "ok": True,
            "container": cname,
            "image": image,
            "url": f"http://localhost:{port}",
            "site": "dev.localhost",
            "ready": ready,
            "elapsed_s": round(time.time() - t0, 1),
        }

    # Verify container is actually running before any podman exec!
    chk = subprocess.run([podman, "inspect", "-f", "{{.State.Running}}", cname], text=True, capture_output=True, timeout=15)
    if chk.returncode != 0 or chk.stdout.strip() != "true":
        return {"ok": False, "error": f"Container '{cname}' is not running. Run sne_manage(action='start', ...) first."}

    if action == "install_app":
        an = _slug(str(args.get("app_name") or ""))
        # Ensure mounted local app is registered in bench env and sites/apps.txt before install-app
        prep_cmd = (
            f"cd /home/frappe/frappe-bench && "
            f"test -d apps/{an} && "
            f"(grep -qxF '{an}' sites/apps.txt || echo '{an}' >> sites/apps.txt) && "
            f"./env/bin/pip install --no-build-isolation --no-deps -e apps/{an} && "
            f"bench --site dev.localhost install-app {an} && "
            f"bench --site dev.localhost set-config developer_mode 1 --parse"
        )
        r = subprocess.run([podman, "exec", cname, "bash", "-c", prep_cmd], text=True, capture_output=True, timeout=240)
        return {"ok": r.returncode == 0, "app_name": an, "stdout": r.stdout[-1200:], "stderr": r.stderr[-800:]}

    if action == "migrate":
        r = subprocess.run([podman, "exec", cname, "bench", "--site", "dev.localhost", "migrate"], text=True, capture_output=True, timeout=180)
        return {"ok": r.returncode == 0, "stdout": r.stdout[-1000:], "stderr": r.stderr[-600:]}

    if action == "run_tests":
        an = _slug(str(args.get("app_name") or ""))
        r = subprocess.run([podman, "exec", cname, "bench", "--site", "dev.localhost", "run-tests", "--app", an], text=True, capture_output=True, timeout=300)
        return {"ok": r.returncode == 0, "app_name": an, "stdout": r.stdout[-1500:], "stderr": r.stderr[-800:]}

    return {"ok": False, "error": f"Unsupported action '{action}'"}


def tool_validate_frappe_app(args: dict[str, Any]) -> dict[str, Any]:
    app_path = pathlib.Path(str(args["app_path"])).expanduser().resolve()
    if not app_path.is_dir():
        return {"ok": False, "errors": [f"Directory does not exist: {app_path}"]}

    errors: list[str] = []
    py_checked = 0
    dt_checked = 0

    for f in sorted(app_path.rglob("*")):
        if not f.is_file() or any(part in (".git", "__pycache__", "node_modules", ".ruff_cache") for part in f.parts):
            continue
        if f.suffix == ".py":
            py_checked += 1
            txt = f.read_text(encoding="utf-8", errors="replace")
            try:
                ast.parse(txt)
            except SyntaxError as exc:
                errors.append(f"Python SyntaxError in {f.relative_to(app_path)}: {exc}")
            if f.name.startswith("test_") and "db.commit(" in txt:
                errors.append(f"Forbidden frappe.db.commit() inside test file {f.relative_to(app_path)}")
        elif f.suffix == ".json" and "doctype" in f.parts:
            dt_checked += 1
            try:
                obj = json.loads(f.read_text(encoding="utf-8"))
            except Exception as exc:
                errors.append(f"Invalid JSON in {f.relative_to(app_path)}: {exc}")
                continue
            if obj.get("doctype") != "DocType":
                errors.append(f"{f.relative_to(app_path)}: missing doctype='DocType'")
            if not isinstance(obj.get("fields"), list) or not obj["fields"]:
                errors.append(f"{f.relative_to(app_path)}: fields must be a non-empty list")
            else:
                fnames = set()
                for fld in obj["fields"]:
                    ft = fld.get("fieldtype")
                    fn = fld.get("fieldname")
                    if fn:
                        fnames.add(fn)
                    if ft not in VALID_FIELDTYPES:
                        errors.append(f"{f.relative_to(app_path)}: invalid fieldtype '{ft}' on '{fn}'")
                    if ft in ("Link", "Table", "Table MultiSelect") and not str(fld.get("options") or "").strip():
                        errors.append(f"{f.relative_to(app_path)}: '{ft}' field '{fn}' missing options")
                fo = obj.get("field_order")
                if isinstance(fo, list) and not fnames.issubset(set(fo)):
                    errors.append(f"{f.relative_to(app_path)}: field_order missing fields {sorted(fnames - set(fo))}")
            if not f.with_suffix(".py").is_file():
                errors.append(f"{f.relative_to(app_path)}: missing matching controller {f.with_suffix('.py').name}")

    return {
        "ok": len(errors) == 0,
        "app_path": str(app_path),
        "python_files_checked": py_checked,
        "doctype_jsons_checked": dt_checked,
        "errors": errors,
    }


TOOL_HANDLERS = {
    "scaffold_frappe_app": tool_scaffold_frappe_app,
    "create_doctype": tool_create_doctype,
    "sne_manage": tool_sne_manage,
    "validate_frappe_app": tool_validate_frappe_app,
}


# ---------------------------------------------------------------------------
# Minimal Stdio JSON-RPC 2.0 MCP Transport (supports both NDJSON & Content-Length)
# ---------------------------------------------------------------------------

def _read_message() -> tuple[dict[str, Any] | None, bool]:
    """Read one MCP JSON-RPC message from stdin. Returns (msg, used_content_length)."""
    stdin = sys.stdin.buffer
    while True:
        line = stdin.readline()
        if not line:
            return None, False
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(b"{"):
            return json.loads(stripped.decode("utf-8")), False
        # Header-framed (Content-Length: N\r\n\r\n<body>)
        headers: dict[str, str] = {}
        cur = line
        while cur and cur.strip():
            if b":" in cur:
                k, v = cur.decode("ascii", errors="replace").split(":", 1)
                headers[k.strip().lower()] = v.strip()
            cur = stdin.readline()
        length = int(headers.get("content-length", "0"))
        if length <= 0:
            return None, True
        body = stdin.read(length)
        return json.loads(body.decode("utf-8")), True


def _write_message(msg: dict[str, Any], use_content_length: bool) -> None:
    raw = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    out = sys.stdout.buffer
    if use_content_length:
        out.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii"))
        out.write(raw)
    else:
        out.write(raw + b"\n")
    out.flush()


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = req.get("method")
    req_id = req.get("id")
    params = req.get("params") or {}

    # Notifications have no id and expect no response
    if req_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}
    if method == "tools/call":
        name = params.get("name")
        targs = params.get("arguments") or {}
        fn = TOOL_HANDLERS.get(str(name))
        if fn is None:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": True, "content": [{"type": "text", "text": f"Unknown tool: {name}"}]},
            }
        try:
            res = fn(targs)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "isError": not bool(res.get("ok", True)),
                    "content": [{"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)}],
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"isError": True, "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)})}]},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    while True:
        try:
            msg, framed = _read_message()
        except Exception as exc:
            sys.stderr.write(f"MCP read error: {exc}\n")
            sys.stderr.flush()
            continue
        if msg is None:
            return 0
        resp = handle_request(msg)
        if resp is not None:
            _write_message(resp, use_content_length=framed)


if __name__ == "__main__":
    raise SystemExit(main())
