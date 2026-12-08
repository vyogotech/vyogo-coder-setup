# Vyogo-Coder Setup — OpenCode, Ollama & Frappe v16 Scaffolding MCP

Local IDE setup kit for **[Vyogo-Coder Mini (3B)](https://huggingface.co/vyogotech/Vyogo-Coder-Mini-v1.1b-Ministral-3B-GGUF)** and **Vyogo-Coder Flagship (24B)** with **OpenCode**, **Ollama**, and a zero-dependency **Frappe v16 / Frappista SNE MCP scaffolding server**.

## Why Deterministic Scaffolding Tools?

Small local coding models (like 3B `Q4_K_M` running on 4 GB VRAM laptops) excel at structured tool calls and focused Python edits (`validate()`, hooks, tests), but struggle when asked to hand-write multi-file Frappe DocType JSON or survive interactive `bench new-app` stdin prompts.

`mcp/frappe_scaffold_mcp.py` moves app creation, DocType JSON schema generation, Podman SNE lifecycle management, and static AST/JSON validation into deterministic tools so **Vyogo-Coder Mini v1.3** scaffolds complete Frappe v16 apps in **~94s on a 4 GB GTX 1050 Ti with zero retries and zero hallucinations**.

---

## Quickstart

```bash
git clone https://github.com/vyogotech/vyogo-coder-setup.git
cd vyogo-coder-setup

# Install MCP server + OpenCode preset AND pull vyogo-coder-mini:q4 into Ollama
./install.sh --with-model
```

Or install only the OpenCode preset + MCP server if you already pulled the model:

```bash
./install.sh
```

Verify and launch inside any Frappe workspace directory:

```bash
opencode models ollama   # ollama/vyogo-coder-mini:q4
opencode mcp list        # ✓ vyogo connected
opencode
```

> **Non-interactive CLI / SSH:** always pass `</dev/null` so OpenCode does not wait on stdin:
> ```bash
> opencode run "Create a Frappe v16 app called fleet_ops, add an Equipment Booking DocType, and validate the app." </dev/null
> ```

---

## Included `vyogo` MCP Tools (`mcp/frappe_scaffold_mcp.py`)

Zero external Python dependencies (Python 3 stdlib only; supports both `Content-Length` and NDJSON MCP stdio framing):

| Tool | Purpose |
| --- | --- |
| `vyogo_scaffold_frappe_app` | Runs Frappista SNE `bench new-app --no-git` non-interactively via `podman run --rm -i` and tar-streams the generated app to host (no stdin hangs or UID/SELinux mount issues), with a pure-Python v16 fallback if offline |
| `vyogo_create_doctype` | Deterministically generates schema-validated `<slug>.json`, tab-indented `<slug>.py` controller (accepting optional `controller_code` with automatic tab normalization + `ast.parse()` validation), `test_<slug>.py` (`IntegrationTestCase`, blocking `frappe.db.commit()`), and `__init__.py` (supports child tables, submittable DocTypes, `autoname`, `roles`, and `Link`/`Table` `options` checks) |
| `vyogo_sne_manage` | Manages local Frappista SNE Podman containers (`status`, `start`, `install_app`, `migrate`, `run_tests`, `stop`) with `/api/method/ping` readiness polling |
| `vyogo_validate_frappe_app` | Validates all DocType JSON schemas/fieldtypes/`field_order`/`options`, checks matching controllers exist, AST-parses all `.py` files, and catches forbidden `frappe.db.commit()` in tests |

---

## Recommended Ollama Tuning (4–8 GB VRAM)

Enable Flash Attention and **lossless `q8_0` KV cache** to cut 32K context VRAM footprint from `~5.9 GB` → `~4.3 GB` without hurting tool-calling accuracy.

On Linux (`systemd`):

```bash
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudo cp ollama/override.conf /etc/systemd/system/ollama.service.d/override.conf
sudo systemctl daemon-reload
sudo systemctl restart ollama
```

On macOS / Windows, export these environment variables before starting `ollama serve`:

```bash
export OLLAMA_FLASH_ATTENTION=1
export OLLAMA_KV_CACHE_TYPE=q8_0
export OLLAMA_NUM_PARALLEL=1
```

> **Avoid `OLLAMA_KV_CACHE_TYPE=q4_0` for agentic coding:** 4-bit KV cache quantization degrades long-context attention on multi-tool IDE prompts and causes dropped tool arguments. Use `q8_0` (or `f16` on 8+ GB GPUs).

---

## Using with Cline / Roo Code / Continue

Configure an **OpenAI Compatible** provider pointing to Ollama:

- **Base URL:** `http://127.0.0.1:11434/v1`
- **API Key:** `ollama`
- **Model ID:** `vyogo-coder-mini:q4`
- **Context Window:** `32768`
- **Native Tool Calling:** Enabled (`tools: true`)

Register the MCP server in your client's MCP config:

```json
{
  "mcpServers": {
    "vyogo": {
      "command": "python3",
      "args": ["/path/to/vyogo-coder-setup/mcp/frappe_scaffold_mcp.py"]
    }
  }
}
```

---

## Running Unit Tests

```bash
python3 -m unittest discover -s tests -v
```

---

## Repository Layout

```text
vyogo-coder-setup/
├── install.sh                   # One-command Linux/macOS installer
├── mcp/
│   └── frappe_scaffold_mcp.py   # Zero-dependency Frappe v16 / SNE MCP server
├── opencode/
│   └── opencode.json            # Lean 'mini' OpenCode agent + Ollama + vyogo MCP preset
├── ollama/
│   └── override.conf            # 4–8 GB VRAM systemd override (Flash Attention + q8_0 KV)
└── tests/
    └── test_mcp.py              # Stdio JSON-RPC 2.0 unit tests
```

## License

- Setup scripts, presets, and `frappe_scaffold_mcp.py` in this repository are licensed under the **MIT License** (see [`LICENSE`](./LICENSE)).
- Vyogo-Coder model weights on Hugging Face (`vyogotech/Vyogo-Coder-Mini-v1.1b-Ministral-3B-GGUF`) are licensed under the **Elastic License 2.0 (`ELv2`)**.
