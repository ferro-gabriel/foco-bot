"""Leva ao painel os resultados da conta usada até 19/11/2026, guardados no histórico deste repositório.

Uso (uma vez):  python tools/importar_conta_anterior.py
Lê STATE_KEY do .env e pede a chave do painel sem mostrar na tela. Repetir não duplica nada.
"""
import getpass
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
from cryptography.fernet import Fernet  # noqa: E402

FILE = "state/state.enc"


def main():
    key = next(line.split("=", 1)[1].strip().strip('"') for line in open(".env") if line.startswith("STATE_KEY="))
    rev = subprocess.check_output(["git", "log", "--before=2026-11-20T00:00:00-03:00", "-1", "--format=%H", "--", FILE], text=True).strip()
    sales = json.loads(Fernet(key.encode()).decrypt(subprocess.check_output(["git", "show", f"{rev}:{FILE}"])))["sales"]
    print(f"{len(sales)} eventos, R$ {sum(v['revenue'] for v in sales.values()):.2f}")
    if not os.environ.get("PAINEL_KEY"):
        os.environ["PAINEL_KEY"] = getpass.getpass("Chave do painel: ").strip()
    from foco import painel
    print(painel.push({"tipo": "conta", "conta": {"id": "anterior", "nome": "Conta anterior", "historico": True},
                       "vendas": list(sales.values()), "pedidos": []}))


if __name__ == "__main__":
    main()
