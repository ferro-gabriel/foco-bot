"""Alimenta o painel (goaspekto.com.br/focoradical). O painel nunca recebe cookie, senha,
dados bancários nem dados de comprador: só números de venda, eventos e agenda."""
import os

import requests

from . import events as ev_mod, sales as sales_mod

URL = "https://goaspekto.com.br/focoradical/ingest.php"
AVISOS_URL = "https://goaspekto.com.br/sistema/avisos.php"
EVENT_FIELDS = ("id", "title", "sport", "city", "uf", "date", "status", "deadline", "vagas", "partnership", "link", "panel",
                "site", "commission", "photographers", "waitlist", "price_premium", "price_high", "price_medium", "price_low",
                "price_video", "organizer", "launch", "km", "min", "line_km", "score", "reasons", "relevant", "level_ok",
                "org_phone", "points", "credits", "identification", "partnership_label", "exclusivity", "slot_limit", "min_level",
                "min_resolution", "upload_limit", "address", "briefing", "group", "conflicts")
VERSION = 2           # mudou o que o painel mostra: a lista completa é enviada na hora, sem esperar a varredura
ANALYSIS_VERSION = "v2"
ANALYSES_PER_RUN = 5  # cada análise são 5 consultas: aos poucos, para não apertar o site


def enabled():
    return bool(os.environ.get("PAINEL_KEY", "").strip())


def push(body):
    """POST autenticado. Levanta exceção se o painel recusar (quem chama registra na saúde)."""
    r = requests.post(os.environ.get("PAINEL_URL") or URL, json=body, timeout=40,
                      headers={"Authorization": f"Bearer {os.environ['PAINEL_KEY'].strip()}", "User-Agent": "foco-bot"})
    r.raise_for_status()
    out = r.json()
    if not out.get("ok"):
        raise RuntimeError(f"painel recusou: {str(out.get('error'))[:120]}")
    return out


def avisos(received):
    """Fila do Aspekto OS (aprovações e resumo do dia) -> (avisos, erro do resumo). `received`: ids já entregues."""
    r = requests.post(os.environ.get("AVISOS_URL") or AVISOS_URL, json={"recebidos": received}, timeout=40,
                      headers={"Authorization": f"Bearer {os.environ['PAINEL_KEY'].strip()}", "User-Agent": "foco-bot"})
    r.raise_for_status()
    out = r.json()
    return out.get("avisos") or [], out.get("erro")


def slim(ev, research=None):
    d = {k: ev.get(k) for k in EVENT_FIELDS}
    r = (research or {}).get(ev["id"])
    if r:
        d["pesquisa"] = {k: v for k, v in r.items() if k != "t"}
    return d


def push_events(events, research=None, full=False):
    """full=True: lista completa (o que sumiu dela deixa de estar disponível no painel)."""
    keep = [x for x in events if x.get("relevant") or x.get("mine") or (x.get("km") or 9999) <= 300]
    return push({"tipo": "eventos", "completo": full, "eventos": [slim(x, research) for x in keep]})


def group_orders(items, comp_ids):
    out = {}
    for i in items:
        o = out.setdefault(i["order"], {"id": i["order"], "evento": sales_mod.comp_of(i["code"], comp_ids), "pago_em": i["paid_at"],
                                        "pagamento": i["payment"], "itens": 0, "comissao": 0.0, "tipos": {}})
        o["itens"] += 1
        o["comissao"] = round(o["comissao"] + i["commission"], 2)
        kind = (i["res"] or "Vídeo").split()[0]
        o["tipos"][kind] = o["tipos"].get(kind, 0) + 1
    return list(out.values())


def analyse(client, cid):
    """Números da Foco 3.0 para um evento seu: enviadas x vendidas, horários, média dos fotógrafos, posição."""
    a = client.get_json("/next-api/photographer-dashboard/event-analysis", {"competitionId": cid})
    perf = client.get_json("/next-api/accounting/event-performance-by-competition", {"competition_id": cid})
    live = client.get_json("/next-api/photographer-dashboard/live", {"competitionId": cid})
    det = client.get_json("/next-api/photographer-events/detail", {"id": cid})
    res = client.get_json("/next-api/photographer-events/performance", {"id": cid})
    op = det.get("organizerContact") or {}
    b = next((x for x in perf.get("breakdowns") or [] if x.get("role") == "photographer"), {})
    conv, hist = a.get("conversion") or {}, a.get("histogram") or {}
    return {
        "bruto": (live.get("sales") or {}).get("gross"),
        "fotos_enviadas": conv.get("photosUploaded"), "videos_enviados": conv.get("videosUploaded"),
        "taxa_foto": conv.get("photoRate"), "taxa_video": conv.get("videoRate"),
        "horas": [{k: h.get(k) for k in ("hour", "uploaded", "sold")} for h in hist.get("hours") or []],
        "colegas": b.get("eventPeerCount"), "media_evento": b.get("eventAverageTotalIncome"),
        "vs_media": b.get("eventAverageComparisonPercent"),
        "melhor_dia": (b.get("bestDay") or {}).get("date"), "hora_compra": (b.get("peakHour") or {}).get("hourStart"),
        "fotografos": det.get("photographersCount"), "posicao": det.get("ranking"),
        "comissao_pct": (det.get("commissions") or {}).get("officialRate"),
        "cidade": det.get("place"), "uf": det.get("stateAbbreviation"),
        "proprio": bool(det.get("isAllSpot")),
        "op": op.get("name"), "op_fone": "".join(c for c in str(op.get("phoneDisplay") or "") if c.isdigit()) or None,
        "parceria": (det.get("partnershipBadge") or {}).get("label"), "exclusividade": (det.get("partnershipBadge") or {}).get("exclusivityLabel"),
        "pontos": det.get("points"), "site": ev_mod._site(det.get("externalLink")),
        "resolucoes": {r.get("key"): r.get("total") for r in res.get("byResolution") or [] if r.get("total")},
        "primeira_foto": hist.get("firstShot"), "ultima_foto": hist.get("lastShot"),
        "por_foto": b.get("avgPerPhoto"), "por_video": b.get("avgPerVideo"), "media_fotos": b.get("eventAveragePhotoCount"),
        "loja_pct": b.get("storeSharePercent"), "melhor_dia_pct": (b.get("bestDay") or {}).get("percentOfTotal"),
        "ultima_venda": (live.get("sales") or {}).get("lastSale"),
        "pedidos_brutos": {str(o["id"]): o.get("gross") for o in live.get("recentOrders") or []},
    }


def monthly(ov):
    """Faturamento por mês do PAGAMENTO, como a Foco mostra. `propria` = só esta conta; `foco` = o quadro
    "Meu faturamento", que soma também a conta antiga da mesma pessoa (4 meses fechados + o atual)."""
    level, cur = ov.get("level") or {}, str((ov.get("monthMetrics") or {}).get("month") or "")
    out = {}
    for m in ov.get("monthly") or []:
        if m.get("month") and m.get("commission") is not None:
            out.setdefault(m["month"], {})["propria"] = m["commission"]
    if len(cur) == 7 and cur[4] == "-":
        n = int(cur[:4]) * 12 + int(cur[5:]) - 1
        vals = [m.get("sales") for m in level.get("months") or []]
        for back, v in enumerate(reversed(vals), 1):
            if v is not None:
                out.setdefault(f"{(n - back) // 12}-{(n - back) % 12 + 1:02d}", {})["foco"] = v
        if level.get("currentMonthCommission") is not None:
            out.setdefault(cur, {})["foco"] = level["currentMonthCommission"]
    return out


def collect(client, acc, sub):
    """Tudo o que o painel mostra de uma conta. `sub` é a memória dessa conta; as marcas só avançam
    depois que o painel confirma (commit), então uma falha de rede é reenviada na próxima."""
    mem = sub.setdefault("painel", {})
    sales = sales_mod.fetch_sales(client)
    items = sales_mod.fetch_confirmed(client, older_than=mem.get("ate") or "2000", max_pages=40)
    orders = group_orders(items, sales)
    sig = {cid: f"{ANALYSIS_VERSION}|{s['orders']}|{s['photos']}|{s['videos']}|{s['revenue']}" for cid, s in sales.items()}
    known = mem.get("analises") or {}
    todo = sorted((c for c in sales if known.get(c) != sig[c]),
                  key=lambda c: "".join(reversed(sales[c]["date"].split("/"))), reverse=True)[:ANALYSES_PER_RUN]
    analyses = {cid: analyse(client, cid) for cid in todo}
    saldo = client.get_json("/next-api/painel-financeiro/saldo")
    ov = client.get_json("/next-api/photographer-dashboard/overview")
    tr = client.get_json("/next-api/report/transfer-history")
    agenda = ev_mod.fetch_agenda(client)
    level = ov.get("level") or {}
    body = {
        "tipo": "conta", "conta": {"id": acc["id"], "nome": acc["label"]},
        "resumo": {
            "disponivel": saldo.get("availableAmount"), "a_liberar": saldo.get("waitingFundsAmount"),
            "sacado": saldo.get("transferredAmount"),
            "proximas": [{"data": u.get("date"), "valor": u.get("amount")} for u in saldo.get("upcoming") or []],
            "nivel": level.get("currentLevel"), "nivel_media": level.get("average"), "proximo_nivel": level.get("nextLevelName"),
            "proximo_nivel_media": level.get("nextLevelThreshold"),
            "pontos": (ov.get("wallet") or {}).get("points"), "creditos": (ov.get("wallet") or {}).get("credits"),
            "mes": ov.get("monthMetrics"),
            "saques": [{"em": t.get("dateCreated"), "valor": t.get("amount"), "situacao": t.get("statusLabel")} for t in tr.get("items") or []],
        },
        "vendas": [dict(s, analise=analyses.get(cid)) for cid, s in sales.items()],
        "pedidos": orders,
        "meses": monthly(ov),
        "agenda": [{"id": k, "situacao": v["mine"], "nome": v["title"], "data": v["date"], "cidade": v["city"], "uf": v["uf"],
                    "panel": v["panel"]} for k, v in agenda.items()],
    }

    def commit():
        mem["analises"] = {c: s for c, s in {**known, **{c: sig[c] for c in todo}}.items() if c in sales}
        paid = [i["paid_at"] for i in items if i["paid_at"]]
        if paid:  # volta 3 dias: pagamento confirmado com atraso (boleto) ainda entra
            from datetime import datetime, timedelta
            mem["ate"] = (datetime.fromisoformat(max(paid)) - timedelta(days=3)).isoformat()
    return body, commit
