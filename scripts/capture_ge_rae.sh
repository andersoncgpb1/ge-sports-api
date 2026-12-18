#!/usr/bin/env bash
set -euo pipefail

# Instala (se ainda não tiver) o reverse-api-engineer com modo manual (Playwright):
#   pip install "reverse-api-engineer[manual]"
#   playwright install chromium

TARGET_URL="${1:-https://ge.globo.com/pb/futebol/campeonato-paraibano/}"

echo "Abrindo reverse-api-engineer para: ${TARGET_URL}"
echo "1) Quando o navegador abrir, navegue pelas rodadas (1ª, 2ª, 3ª...)."
echo "2) Feche o navegador para o reverse-api-engineer gerar o cliente tipado."
echo ""

reverse-api-engineer --mode manual \
  "Capture all rounds, matches, and standings endpoints from ${TARGET_URL} and generate a typed Python API client in scripts/ge_api/api_client.py"
