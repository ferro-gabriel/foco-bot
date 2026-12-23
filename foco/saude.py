"""Registro de funcionamento: última vez que cada tarefa deu certo, quanto demorou e os últimos erros.
Fica na memória criptografada; aparece no /status e na aba Bot do painel."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
MAX_LOG = 60


def _now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def ok(state, job, ms=None):
    j = state.setdefault("saude", {}).setdefault("jobs", {}).setdefault(job, {})
    j.update(ok=_now(), ms=ms, falhas=0)


def fail(state, job, ex):
    s = state.setdefault("saude", {})
    j = s.setdefault("jobs", {}).setdefault(job, {})
    msg = f"{type(ex).__name__}: {ex}"[:240]
    j.update(erro=_now(), msg=msg, falhas=(j.get("falhas") or 0) + 1)
    log = s.setdefault("log", [])
    if log and log[-1]["job"] == job and log[-1]["msg"] == msg:  # mesmo erro em seguida: só conta
        log[-1].update(em=_now(), n=log[-1].get("n", 1) + 1)
    else:
        log.append({"em": _now(), "job": job, "msg": msg, "n": 1})
    del log[:-MAX_LOG]


class timed:
    """with timed(state, "vigia"): ...  registra sucesso, duração e erro (o erro segue subindo)."""

    def __init__(self, state, job):
        self.state, self.job = state, job

    def __enter__(self):
        self.t = time.monotonic()
        return self

    def __exit__(self, typ, ex, tb):
        if ex is None:
            ok(self.state, self.job, round((time.monotonic() - self.t) * 1000))
        elif isinstance(ex, Exception):
            fail(self.state, self.job, ex)
        return False
