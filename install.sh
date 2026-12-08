#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OPENCODE_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
MCP_DIR="$OPENCODE_DIR/mcp"

WITH_MODEL=0
QUANT="Q4_K_M"
ALIAS="vyogo-coder-mini:q4"

usage() {
  cat <<EOF
Usage: ./install.sh [OPTIONS]

Installs the Vyogo Frappe v16 scaffolding MCP server and OpenCode preset.

Options:
  --with-model         Also pull Vyogo-Coder Mini from Hugging Face into Ollama and create alias
  --quant Q4_K_M|Q8_0  GGUF quantization to pull with --with-model (default: Q4_K_M)
  -h, --help           Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --with-model)
      WITH_MODEL=1
      shift
      ;;
    --quant)
      QUANT="${2:-Q4_K_M}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

echo "==> Installing frappe_scaffold_mcp.py to $MCP_DIR"
mkdir -p "$MCP_DIR"
cp "$SCRIPT_DIR/mcp/frappe_scaffold_mcp.py" "$MCP_DIR/frappe_scaffold_mcp.py"
chmod +x "$MCP_DIR/frappe_scaffold_mcp.py"

if [[ -f "$OPENCODE_DIR/opencode.json" ]]; then
  BACKUP="$OPENCODE_DIR/opencode.json.bak.$(date +%Y%m%d%H%M%S)"
  echo "==> Backing up existing opencode.json to $BACKUP"
  cp "$OPENCODE_DIR/opencode.json" "$BACKUP"
fi

echo "==> Installing OpenCode preset to $OPENCODE_DIR/opencode.json"
cp "$SCRIPT_DIR/opencode/opencode.json" "$OPENCODE_DIR/opencode.json"

if [[ "$WITH_MODEL" -eq 1 ]]; then
  if ! command -v ollama >/dev/null 2>&1; then
    echo "Error: ollama not found in PATH. Install Ollama first: https://ollama.com" >&2
    exit 1
  fi
  HF_REF="hf.co/vyogotech/Vyogo-Coder-Mini-v1.1b-Ministral-3B-GGUF:${QUANT}"
  echo "==> Pulling $HF_REF"
  ollama pull "$HF_REF"
  echo "==> Aliasing as $ALIAS"
  ollama cp "$HF_REF" "$ALIAS"
fi

if command -v opencode >/dev/null 2>&1; then
  echo "==> Verifying OpenCode MCP connection"
  opencode mcp list || true
else
  echo "Note: 'opencode' CLI not found in PATH. Install OpenCode, then run: opencode mcp list"
fi

echo ""
echo "Done! Next steps:"
if [[ "$WITH_MODEL" -eq 0 ]]; then
  echo "  1. Pull model in Ollama:"
  echo "     ollama pull hf.co/vyogotech/Vyogo-Coder-Mini-v1.1b-Ministral-3B-GGUF:Q4_K_M"
  echo "     ollama cp hf.co/vyogotech/Vyogo-Coder-Mini-v1.1b-Ministral-3B-GGUF:Q4_K_M vyogo-coder-mini:q4"
fi
echo "  2. Launch OpenCode in any Frappe workspace:"
echo "     opencode"
