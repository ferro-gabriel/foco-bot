#!/bin/bash
# Liga o bot ao painel. Antes: no painel, Ajustes > Criar chave, e copie a chave.
# Lê a chave da área de transferência (sem mostrar), guarda no GitHub e leva a conta antiga ao painel.
set -euo pipefail
cd "$(dirname "$0")/.."
K="$(pbpaste | tr -d '[:space:]')"
if [[ ! "$K" =~ ^foco_[0-9a-f]{48}$ ]]; then echo "O que está copiado não é a chave do painel. Copie a chave de novo e repita."; exit 1; fi
V="$HOME/.cache/foco-bot-venv"
[ -x "$V/bin/python" ] || { echo "Preparando (só na primeira vez)..."; python3 -m venv "$V"; "$V/bin/pip" -q install -r requirements.txt; }
echo "Levando a conta antiga ao painel..."
PAINEL_KEY="$K" "$V/bin/python" tools/importar_conta_anterior.py
if [ -z "${SO_TESTE:-}" ]; then printf %s "$K" | gh secret set PAINEL_KEY; fi
printf '' | pbcopy
echo "Pronto. O bot começa a enviar os dados na próxima rodada (até 50 minutos)."
