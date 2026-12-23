"""Bot da Foco Radical do Gabriel.

Uso:
  python main.py listen     # o que o GitHub roda: responde comandos na hora; vendas e eventos novos a cada 3 min
  python main.py auto       # uma rodada só: comandos pendentes, vendas e tarefas do horário
  python main.py events     # checa eventos disponíveis agora
  python main.py sales      # checa vendas novas agora
  python main.py report     # relatório diário agora
  python main.py weekly     # relatório semanal agora
  python main.py test       # testa login e mostra um resumo, sem mandar nada
"""
import html
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from foco import config, events as ev_mod, geo, painel, pesquisa, sales as sales_mod, saude, state as st
from foco.client import FocoClient
from foco.telegram import Telegram

TZ = ZoneInfo("America/Sao_Paulo")
WEEKDAYS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]

# Eventos que você está trabalhando agora: ganham relatório detalhado todo dia
FOCUS_EVENTS = {}  # ex.: {"269944": "Vila Germânica – Oktoberfest 2026"}
# Palavras que SEMPRE geram alerta, mesmo fora dos filtros
WATCH_WORDS = ["oktoberfest", "vila germânica", "vila germanica", "sommerfest", "marejada", "fenarreco", "schützenfest", "fenachopp"]


def now():
    return datetime.now(TZ)


def brl(v):
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def e(s):
    return html.escape(str(s or ""))


# ============================================================ EVENTOS

def fmt_event(ev):
    d = datetime.fromisoformat(ev["date"]) if ev.get("date") else None
    dist = ""
    if ev.get("km") is not None:
        h, m = divmod(ev.get("min") or 0, 60)
        dist = f" · 🚗 {ev['km']} km ({h}h{m:02d})"
    extra = []
    if ev.get("photographers"):
        extra.append(f"👥 {int(ev['photographers'])} fotógrafos")
    if ev.get("waitlist"):
        extra.append(f"⏳ {int(ev['waitlist'])} na lista de espera")
    if ev.get("vagas") is not None:
        extra.append(f"🎟 {ev['vagas']} vagas")
    if ev.get("partnership") == "oficial":
        extra.append("🤝 Parceria Foco")
    if ev.get("commission"):
        extra.append(f"💵 {int(ev['commission'])}%")
    prices = [f"{lbl} {brl(ev[k])}" for k, lbl in (("price_premium", "Premium"), ("price_high", "Alta"),
              ("price_medium", "Média"), ("price_low", "Baixa"), ("price_video", "Vídeo")) if ev.get(k)]
    info = []
    if ev.get("credits"):
        info.append(f"🪙 {int(ev['credits'])} créditos")
    if ev.get("points"):
        info.append(f"🏅 {int(ev['points'])} pontos")
    if ev.get("organizer"):
        info.append(f"🏢 OP {e(ev['organizer'])}" + (f" {e(ev['org_phone'])}" if ev.get("org_phone") else ""))
    if ev.get("launch"):
        info.append(f"🚀 lançamento {e(ev['launch'])}")
    deadline = ""
    if ev.get("deadline"):
        try:
            dl = datetime.strptime(ev["deadline"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
            hrs = (dl - now()).total_seconds() / 3600
            if 0 < hrs < 72:
                deadline = f" · ⏰ fecha em {int(hrs)}h"
        except ValueError:
            pass
    links = [f'<a href="{ev_mod.panel_link(ev["id"])}">abrir na Foco</a>']
    if ev.get("site"):
        links.append(f'<a href="{e(ev["site"])}">site oficial</a>')
    if ev.get("link"):
        links.append(f'<a href="{e(ev["link"])}">página pública</a>')
    lines = [
        f"<b>{e(ev['title'])}</b>",
        f"📍 {e(ev['city'])}/{e(ev['uf'])}{dist} · 📅 {WEEKDAYS[d.weekday()] + ' ' + d.strftime('%d/%m') if d else '?'}",
        f"🏷 {e(ev['sport'])}" + (" · " + " · ".join(extra) if extra else ""),
        f"⭐ <b>{ev['score']}</b>/10 · {ev_mod.STATUS_LABEL.get(ev['status'], ev['status'])}{deadline}",
        *(["💲 " + " · ".join(prices)] if prices else []),
        *([" · ".join(info)] if info else []),
        " · ".join(links),
    ]
    if ev.get("mine") == "inscrito":
        lines.insert(1, "✅ <b>Você já está inscrito</b>")
    elif ev.get("mine") == "espera":
        lines.insert(1, "⏳ <b>Você já pediu (lista de espera, aguardando aprovação)</b>")
    if ev.get("conflicts"):
        lines.insert(1, "⚠️ Nesse dia você já tem: " + "; ".join(e(c) for c in ev["conflicts"]))
    return "\n".join(lines)


def event_buttons(ev):
    """Botões do aviso: o primeiro cai direto na página do evento, onde fica "Confirmar inscrição"."""
    label = {"aberto": "Abrir e me inscrever", "espera": "Abrir e entrar na lista de espera"}.get(ev["status"], "Abrir na Foco")
    if ev.get("mine"):
        label = "Abrir na Foco"
    return [(label, ev_mod.panel_link(ev["id"])), ("Site oficial", ev.get("site"))]


def quiet():
    start, end = config.QUIET_HOURS
    return now().hour >= start or now().hour < end


def mark_agenda(events, agenda):
    """Marca o que já é seu e avisa conflito de data com eventos em que você está inscrito."""
    by_date = {}
    for a in agenda.values():
        if a.get("date") and a.get("mine") == "inscrito":
            by_date.setdefault(a["date"], []).append(a)
    for ev in events:
        mine = agenda.get(ev["id"])
        ev["mine"] = mine["mine"] if mine else None
        same_day = [a for a in by_date.get(ev.get("date"), []) if a["id"] != ev["id"]]
        ev["conflicts"] = [a["title"].title()[:45] for a in same_day]
    return events


def get_agenda(client, state):
    agenda = ev_mod.fetch_agenda(client)
    cache = state.setdefault("geo", {})
    for a in agenda.values():
        if a.get("city"):
            a.update(geo.distance(a["city"], a["uf"], cache))
    return agenda


def add_rankings(client, agenda):
    """Sua classificação em cada evento confirmado (o painel não mostra na lista de espera)."""
    for a in agenda.values():
        if a.get("mine") == "inscrito":
            try:
                a["rank"] = ev_mod.fetch_ranking(client, a["id"])
            except Exception as ex:
                print("classificação indisponível:", a["id"], ex)
    return agenda


def fmt_agenda(agenda):
    def line(a):
        d = datetime.fromisoformat(a["date"])
        dist = f" · 🚗 {a['km']} km" if a.get("km") is not None else ""
        rank = f"\n      🏆 {a['rank'][0]}º de {a['rank'][1]} fotógrafos" if a.get("rank") else ""
        return (f"<b>{WEEKDAYS[d.weekday()]} {d.strftime('%d/%m/%y')}</b> · {e(a['title'].title())}\n"
                f"      📍 {e(a['city'])}/{e(a['uf'])}{dist}{rank}")

    confirmed = sorted([a for a in agenda.values() if a["mine"] == "inscrito"], key=lambda x: x["date"])
    pending = sorted([a for a in agenda.values() if a["mine"] == "espera"], key=lambda x: x["date"])
    lines = ["🗓 <b>Sua agenda (Minha Agenda)</b>"]
    if confirmed:
        per_day = {}
        for a in confirmed:
            per_day.setdefault(a["date"], []).append(a)
        for a in confirmed:
            warn = " ⚠️ <i>2+ eventos no dia</i>" if len(per_day[a["date"]]) > 1 else ""
            lines.append("✅ " + line(a) + warn)
        if not any(a.get("rank") for a in confirmed):
            lines.append("⚠️ <i>Não consegui ler sua classificação nos eventos (o painel mudou?)</i>")
    else:
        lines.append("Nenhum evento confirmado daqui pra frente.")
    if pending:
        lines.append("\n⏳ <b>Aguardando aprovação (lista de espera)</b>")
        lines += ["⏳ " + line(a) for a in pending]
    return "\n".join(lines)


def check_agenda_changes(agenda, tg, state):
    old = state.get("agenda")
    state["agenda"] = {k: {"mine": v["mine"], "title": v["title"], "date": v["date"]} for k, v in agenda.items()}
    if old is None:
        return
    for k, v in agenda.items():
        before = (old.get(k) or {}).get("mine")
        if v["mine"] == "inscrito" and before == "espera":
            d = datetime.fromisoformat(v["date"])
            tg.send(f"🎉 <b>Você foi aprovado! Entrou na sua agenda:</b>\n{e(v['title'])}\n📅 {WEEKDAYS[d.weekday()]} {d.strftime('%d/%m')} · 📍 {e(v['city'])}/{e(v['uf'])}")
    for k, v in old.items():
        if k not in agenda and v.get("mine") == "espera" and (v.get("date") or "") >= date.today().isoformat():
            tg.send(f"ℹ️ <b>{e(v['title'])}</b> ({v['date'][8:10]}/{v['date'][5:7]}) saiu da sua lista de espera "
                    "e não entrou na agenda. Pode ter sido recusado ou a lista foi fechada.")


def enrich(events, state):
    cache = state.setdefault("geo", {})
    for ev in events:
        if ev.get("city"):
            ev.update(geo.distance(ev["city"], ev["uf"], cache))
        else:
            ev.update({"km": None, "min": None})
        ev["score"], ev["reasons"] = ev_mod.score(ev)
        text = (ev["title"] + " " + ev["city"]).lower()
        ev["watch"] = any(w in text for w in WATCH_WORDS)
        ev["relevant"] = ev["watch"] or ev_mod.is_relevant(ev)
    return events


def push_sistema(events):
    """Manda as provas recomendadas para a página Corridas do Aspekto OS (se SISTEMA_KEY existir)."""
    import json, os, urllib.request
    key = os.environ.get("SISTEMA_KEY", "").strip()
    if not key:
        return
    pick = sorted([x for x in events if x.get("relevant") or x.get("mine")], key=lambda x: (-x["score"], x.get("date") or ""))[:60]
    def item(ev):
        panel = ev_mod.panel_link(ev["id"])
        sit = {"inscrito": "Inscrito", "espera": "Lista de espera"}.get(ev.get("mine") or "", ev_mod.STATUS_LABEL.get(ev["status"], ev["status"]))
        reasons = ev.get("reasons") or []
        return {"nome": ev["title"], "data": (ev.get("date") or "")[:10] or None, "cidade": f"{ev.get('city', '')}/{ev.get('uf', '')}".strip("/"),
                "km": ev.get("km"), "nota": ev["score"], "fotografos": int(ev["photographers"]) if ev.get("photographers") else None,
                "situacao": sit, "link": panel, "motivo": ", ".join(reasons[:3]) if isinstance(reasons, list) else str(reasons)[:200]}
    body = json.dumps({"ops": [{"op": "foco.set", "eventos": [item(x) for x in pick]}]}).encode()
    req = urllib.request.Request(os.environ.get("SISTEMA_URL", "https://goaspekto.com.br/sistema/agente.php"), data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "foco-bot"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as ex:  # o sistema fora do ar não pode parar a bot
        print("sistema indisponível:", ex)


def triage(events, state, first_run=False):
    """Compara com o que o bot já viu e decide o que vira aviso. Atualiza a memória ANTES de enviar,
    e o envio tem fila própria: assim um aviso não se perde nem se repete."""
    seen = state.setdefault("events", {})
    new, changed, deadlines = [], [], []
    stamp = now().isoformat(timespec="seconds")
    for ev in events:
        old = seen.get(ev["id"])
        want = ev["relevant"] and not ev["mine"]
        told = True if old and "told" not in old else bool(old and old["told"])  # memória antiga: já avisado
        alerts = dict((old or {}).get("alerts") or {})
        entry = {"title": ev["title"], "date": ev["date"], "status": ev["status"], "score": ev["score"],
                 "deadline_alerted": (old or {}).get("deadline_alerted"), "told": told or bool(want or ev["mine"])}
        if want and not first_run:
            if not told:  # evento novo, ou que só agora ficou grande o bastante para interessar
                new.append(ev)
                alerts[ev["status"]] = stamp
            elif old and ev["status"] != old["status"] and ev["status"] in ev_mod.OPEN_STATUSES:
                last = alerts.get(ev["status"])  # vaga que abre e fecha várias vezes: no máximo 1 aviso por dia
                if not last or (now() - datetime.fromisoformat(last)).total_seconds() > 86400:
                    changed.append((ev, old["status"]))
                    alerts[ev["status"]] = stamp
            if (ev["score"] >= config.GOOD_SCORE or ev["watch"]) and ev["status"] in ev_mod.OPEN_STATUSES and ev.get("deadline"):
                try:
                    dl = datetime.strptime(ev["deadline"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ)
                    hrs = (dl - now()).total_seconds() / 3600
                except ValueError:
                    hrs = None
                if hrs is not None and 0 < hrs < config.DEADLINE_ALERT_HOURS and entry["deadline_alerted"] != ev["deadline"]:
                    entry["deadline_alerted"] = ev["deadline"]
                    if ev not in new:  # o aviso de evento novo já mostra o prazo
                        deadlines.append(ev)
        if alerts:
            entry["alerts"] = alerts
        seen[ev["id"]] = entry
    return new, changed, deadlines


def by_score(xs):
    return sorted(xs, key=lambda x: (-x["score"], x.get("date") or ""))


def announce(tg, new, changed, deadlines):
    silent = quiet()
    for ev in deadlines:
        tg.send("⏰ <b>Cadastro fechando!</b>\n\n" + fmt_event(ev), event_buttons(ev), silent)
    if len(new) > 6:  # muitos de uma vez: um resumo, não uma enxurrada
        top = by_score([x for x in new if x["status"] in ev_mod.OPEN_STATUSES])[:10]
        tg.send(f"🆕 <b>{len(new)} eventos novos</b>. "
                "Os melhores com cadastro ou lista de espera aberta:\n\n" + "\n\n".join(fmt_event(x) for x in top), silent=silent)
    else:
        for ev in by_score(new):  # um aviso por evento, cada um com o próprio botão
            tg.send("🆕 <b>Evento novo</b>\n\n" + fmt_event(ev), event_buttons(ev), silent)
    for ev, old_status in changed:
        what = "abriu vaga" if ev["status"] == "aberto" else "abriu lista de espera"
        tg.send(f"🔔 <b>Mudou: {what}</b> (antes: {ev_mod.STATUS_LABEL.get(old_status, old_status)})\n\n" + fmt_event(ev),
                event_buttons(ev), silent)


def send_events_to_panel(events, state, full):
    if not painel.enabled():
        return
    try:
        with saude.timed(state, "painel-eventos"):
            painel.push_events(events, state.get("pesquisa"), full)
        if full:
            state["painel_versao"] = painel.VERSION
    except Exception as ex:  # painel fora do ar não pode parar o bot
        print("painel indisponível:", type(ex).__name__)


MAX_WATCH_DETAILS = 25
FILL_PER_PASS = 12  # detalhes que faltam no painel, completados aos poucos a cada passada do vigia


def job_watch(client, tg, state):
    """Vigia rápido (a cada ~3 min, dia e noite): lista leve do raio de casa. Só pede detalhes do que é
    novo ou mudou de situação. Retorna quantos eventos avisou."""
    seen = state.get("events")
    if not seen:
        return 0  # a primeira varredura completa monta a base
    raw = ev_mod.fetch_near(client)
    ids = [i for i, it in raw.items() if i not in seen or ev_mod.status_of(it) != seen[i]["status"]]
    ids = sorted(ids, key=int, reverse=True)[:MAX_WATCH_DETAILS]  # número maior = cadastrado há menos tempo
    agenda = {k: dict(v, id=k) for k, v in (state.get("agenda") or {}).items()}
    cache = state.setdefault("ev_details", {})
    if painel.enabled():
        fill = sorted((i for i in raw if i not in ids and ev_mod.outdated(cache, i)), key=lambda i: raw[i].get("date") or "9999")[:FILL_PER_PASS]
        if fill:  # só completa o painel: não gera aviso
            details = ev_mod.fetch_details(client, fill, cache, prune=False)
            send_events_to_panel(mark_agenda(enrich([ev_mod.parse_item(raw[i], details.get(i)) for i in fill], state), agenda), state, full=False)
    if not ids:
        return 0
    details = ev_mod.fetch_details(client, ids, cache, prune=False)
    events = enrich([ev_mod.parse_item(raw[i], details.get(i)) for i in ids], state)
    mark_agenda(events, agenda)
    new, changed, deadlines = triage(events, state)
    announce(tg, new, changed, deadlines)
    send_events_to_panel(events, state, full=False)
    return len(new) + len(changed) + len(deadlines)


def job_events(client, tg, state, morning=False):
    """Varredura completa de SC, PR e RS, de hora em hora: tamanho, preços, agenda e o que fica fora do raio."""
    events = enrich(ev_mod.fetch_all(client, cache=state.setdefault("ev_details", {})), state)
    try:
        agenda = get_agenda(client, state)
        check_agenda_changes(agenda, tg, state)
    except Exception as ex:
        print("agenda indisponível:", type(ex).__name__)
        agenda = {k: dict(v, id=k) for k, v in (state.get("agenda") or {}).items()}
    mark_agenda(events, agenda)
    push_sistema(events)
    first_run = not state.get("events")
    new, changed, deadlines = triage(events, state, first_run)
    seen = state["events"]
    cutoff = (date.today() - timedelta(days=3)).isoformat()  # limpa eventos que já passaram
    for k in [k for k, v in seen.items() if (v.get("date") or "9999") < cutoff]:
        del seen[k]
    relevant = [x for x in events if x["relevant"] and not x["mine"]]

    if first_run:
        top = by_score([x for x in relevant if x["status"] in ev_mod.OPEN_STATUSES])[:10]
        msg = [f"🚀 <b>Bot ligado!</b> Encontrei {len(events)} eventos em SC/PR/RS nos próximos {config.DAYS_AHEAD // 30} meses; "
               f"{len(relevant)} passam nos seus filtros.\n\n<b>Melhores com cadastro aberto agora:</b>"]
        msg += [fmt_event(x) for x in top] or ["Nenhum aberto no momento."]
        tg.send("\n\n".join(msg))
    else:
        announce(tg, new, changed, deadlines)
        if morning:
            top = by_score([x for x in relevant if x["status"] in ev_mod.OPEN_STATUSES and x["score"] >= config.GOOD_SCORE])[:8]
            if top:
                tg.send("☀️ <b>Bom dia! Melhores eventos abertos pra você:</b>\n\n" + "\n\n".join(fmt_event(x) for x in top))
    if painel.enabled():
        pesquisa.update(events, state.setdefault("pesquisa", {}))
    send_events_to_panel(events, state, full=True)


# ============================================================ VENDAS

def when_text(dt):
    """datetime/ISO → 'hoje às 09:00' / 'ontem às 22:15' / '11/10 às 08:00'"""
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return None
    if dt is None:
        return None
    days = (now().date() - dt.date()).days
    day = "hoje" if days == 0 else ("ontem" if days == 1 else dt.strftime("%d/%m"))
    return f"{day} às {dt.strftime('%H:%M')}"


def media_items(client, rows):
    """Baixa os arquivos vendidos (sem marca d'água); se não der, usa a miniatura pública."""
    out = []
    for r in rows:
        data = client.download(r["view"]) if r.get("view") else None
        out.append({"data": data, "url": r.get("img"), "video": r.get("video")})
    return out


def day_stats(items, day):
    xs = [i for i in items if (i.get("paid_at") or "")[:10] == day]
    return sum(i["commission"] for i in xs), len(xs), len({i["order"] for i in xs})


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


def notify_order(client, tg, order, its, s, cid, avg_cache, day=None):
    """Um aviso por pedido: fotos sem marca d'água + tudo que dá pra saber da venda."""
    found = {}
    if cid:
        try:
            found = sales_mod.find_sold(client, cid, [i["code"] for i in its])
        except Exception as ex:
            print("fotos do pedido indisponíveis:", type(ex).__name__)
    rows = [found.get(i["code"]) or {"code": i["code"], "res": i["res"]} for i in its]
    kinds = Counter((i["res"] or "Foto").split()[0] for i in its)
    mix = ", ".join(f"{n} {k}" for k, n in kinds.most_common())
    mine = sum(i["commission"] for i in its)
    try:
        total = sales_mod.fetch_order_total(client, order)
    except Exception:
        total = None
    hours = sorted({r["hour"][:5] for r in rows if r.get("hour")})

    cap = [f"💰 <b>Venda nova!</b> {e(s['name']) if s else 'evento ' + e(cid or '?')}",
           f"🛒 Pedido {e(order)} · {plural(len(its), 'foto', 'fotos')} ({e(mix)})"]
    sold_at = when_text(its[0].get("paid_at"))
    if sold_at:
        cap.append(f"⏰ Pago {sold_at}" + (f" · {e(its[0]['payment'])}" if its[0].get("payment") else ""))
    cap.append(f"💵 Sua parte: <b>+{brl(mine)}</b>" + (f" · cliente pagou {brl(total)}" if total else ""))
    if hours:
        cap.append(("📷 Tirada às " if len(hours) == 1 else "📷 Tiradas às ") + ", ".join(hours[:10]))
    if s:
        cap.append(f"📈 No evento: <b>{brl(s['revenue'])}</b> · {s['photos']} fotos"
                   + (f" · {s['videos']} vídeos" if s.get("videos") else "")
                   + (f" · {s['orders']} pedidos" if s.get("orders") else ""))
        if cid not in avg_cache:
            try:
                avg_cache[cid] = sales_mod.fetch_average(client, cid)[0]
            except Exception:
                avg_cache[cid] = None
        avg = avg_cache[cid]
        if avg:
            cap.append(f"👥 Média dos fotógrafos: {brl(avg)} (você {s['revenue'] / avg:.1f}x)")
    if day:
        cap.append(f"📅 Hoje: <b>{brl(day[0])}</b> em {plural(day[1], 'foto', 'fotos')} ({plural(day[2], 'pedido', 'pedidos')})")
    caption = "\n".join(cap)

    media = media_items(client, [r for r in rows if r.get("view") or r.get("img")])
    if not media:
        tg.send(caption)
    for j in range(0, len(media), 10):  # Telegram aceita até 10 por álbum
        tg.album(media[j:j + 10], caption if j == 0 else f"Pedido {e(order)} (continuação)")


def recent_ids(sales, days=45):
    cutoff = date.today() - timedelta(days=days)
    out = []
    for cid, s in sales.items():
        try:
            d = datetime.strptime(s["date"], "%d/%m/%Y").date()
        except ValueError:
            continue
        if d >= cutoff:
            out.append(cid)
    return out


MAX_ORDER_ALERTS = 8  # mais que isso numa checagem só: um resumo, nunca uma enxurrada


def job_sales(client, tg, state):
    """Checa "Pedidos confirmados" (uma foto por linha, da mais nova pra mais antiga) e avisa cada
    pedido novo uma vez só. Só conta como nova a venda paga depois da última checagem
    (`sales_mark`), então histórico antigo nunca vira aviso. Retorna quantos pedidos foram avisados."""
    for old in ("sold_codes", "sales_retry"):  # memória do painel antigo
        state.pop(old, None)
    t = now()
    today = t.date().isoformat()
    mark = state.get("sales_mark")
    if mark is None and state.get("seen_sales"):  # memória da versão anterior: começa daqui, em silêncio
        state["sales_mark"] = t.isoformat()
        return 0
    if mark is None:  # primeira execução: só grava a base
        items = sales_mod.fetch_confirmed(client, older_than=today)
        current = sales_mod.fetch_sales(client)
        state["sales"] = current
        state["sales_mark"] = max([i["paid_at"] for i in items if i["paid_at"]] + [t.isoformat()])
        state["seen_sales"] = [i["key"] for i in items][:2000]
        year = [v for v in current.values() if v["date"].endswith(str(t.year))]
        rev, n, orders = day_stats(items, today)
        tg.send(f"💰 Monitor de vendas ligado. Ano até agora: <b>{brl(sum(v['revenue'] for v in year))}</b> em "
                f"{sum(v['photos'] for v in year)} fotos.\nHoje: <b>{brl(rev)}</b> em {plural(n, 'foto', 'fotos')}.\n"
                "Vou te avisar a cada venda nova, com as fotos sem marca d'água.")
        return 0

    # margem de 2h para pagamento confirmado com atraso (ex.: boleto)
    floor = (datetime.fromisoformat(mark) - timedelta(hours=2)).isoformat()
    items = sales_mod.fetch_confirmed(client, older_than=min(floor, today))
    known = set(state.get("seen_sales") or [])
    fresh = [i for i in items if i["key"] not in known and (i["paid_at"] or "") > floor]
    if not fresh:
        return 0
    state["sales_mark"] = max([mark] + [i["paid_at"] for i in fresh])
    state["seen_sales"] = ([i["key"] for i in fresh] + state.get("seen_sales", []))[:2000]

    current = sales_mod.fetch_sales(client)
    state["sales"] = current
    orders = {}
    for i in fresh:
        orders.setdefault(i["order"], []).append(i)
    day = day_stats(items, today)
    ordered = sorted(orders, key=lambda o: (orders[o][0].get("paid_at") or "", o))

    if len(ordered) > MAX_ORDER_ALERTS:  # algo fora do normal: um resumo só
        tg.send(f"💰 <b>{len(ordered)} pedidos novos</b> ({plural(len(fresh), 'foto', 'fotos')}): "
                f"<b>+{brl(sum(i['commission'] for i in fresh))}</b>\n"
                f"📅 Hoje: <b>{brl(day[0])}</b> em {plural(day[1], 'foto', 'fotos')}")
        return len(ordered)

    avg_cache = {}
    for n, order in enumerate(ordered):
        its = orders[order]
        cid = sales_mod.comp_of(its[0]["code"], current)
        try:
            notify_order(client, tg, order, its, current.get(cid), cid, avg_cache,
                         day if n == len(ordered) - 1 else None)
        except Exception as ex:  # um pedido com problema não trava os outros nem se repete
            print("aviso de pedido falhou:", type(ex).__name__)
    return len(orders)


# ============================================================ RELATÓRIOS

def bar(n, mx, width=12):
    return "▇" * max(1 if n else 0, round(n / mx * width)) if mx else ""


def sold_key(r):
    return f"{r.get('order', '')}|{r.get('code', '')}"


def focus_block(client, cid, label, since_codes):
    rows = sales_mod.fetch_sold_images(client, cid)
    avg_rev, avg_photos = sales_mod.fetch_average(client, cid)
    types = sales_mod.fetch_image_types(client, cid)
    fresh = [r for r in rows if sold_key(r) not in since_codes] if since_codes is not None else []
    ppo, _ = sales_mod.photos_per_order(rows)
    total_qty = sum(t["qty"] for t in types.values()) or len(rows)
    lines = [f"🎯 <b>{e(label)}</b>"]
    if fresh:
        lines.append(f"Desde o último relatório: <b>{len(fresh)} fotos</b>")
    lines.append(f"Total: {len(rows)} fotos · {ppo:.1f} fotos por pedido")
    if avg_rev:
        lines.append(f"Média dos fotógrafos no evento: {brl(avg_rev)} ({avg_photos:.0f} fotos)")
    if types:
        mix = " · ".join(f"{k.split()[0]} {round(v['qty'] / total_qty * 100)}%" for k, v in types.items())
        lines.append(f"Mix: {mix}")
    base = fresh if len(fresh) >= 5 else rows
    hist = sales_mod.hour_histogram(base)
    if hist:
        mx = max(hist.values())
        order = sorted(hist, key=lambda h: (h + 24 - 12) % 24)  # tarde → madrugada
        lines.append("\n<b>Horário em que as fotos vendidas foram tiradas</b>" + (" (novas)" if base is fresh else "") + ":")
        lines.append("<code>" + "\n".join(f"{h:02d}h {bar(hist[h], mx)} {hist[h]}" for h in order) + "</code>")
        best = sorted(hist, key=lambda h: -hist[h])[:2]
        lines.append(f"🔥 Melhores horários: {', '.join(f'{h:02d}h' for h in best)}")
    return "\n".join(lines), fresh, rows


def job_report(client, tg, state, save=True):
    current = sales_mod.fetch_sales(client)
    state["sales"] = current
    snap = state.get("report_snapshot", {})
    if not snap.get("events"):
        snap = {}
    today = now().date()
    title = f"Relatório de {today.strftime('%d/%m')}" if save else f"Relatório agora ({now().strftime('%H:%M')})"
    lines = [f"📊 <b>{title}</b>"]

    deltas = []
    for cid, s in current.items():
        old = snap.get("events", {}).get(cid, {"revenue": 0, "photos": 0})
        dr, dp = s["revenue"] - old["revenue"], s["photos"] - old["photos"]
        if dp > 0 or dr > 0.009:
            deltas.append((dr, dp, s))
    if snap:
        tot_r = sum(d[0] for d in deltas)
        tot_p = sum(d[1] for d in deltas)
        lines.append(f"Desde o último relatório: <b>{brl(tot_r)}</b> em {tot_p} fotos")
        for dr, dp, s in sorted(deltas, key=lambda x: -x[0])[:8]:
            lines.append(f"• {e(s['name'][:40])}: +{brl(dr)} ({dp} fotos)")

    month = today.strftime("/%m/%Y")
    m_rev = sum(s["revenue"] for s in current.values() if s["date"].endswith(month))
    y_rev = sum(s["revenue"] for s in current.values() if s["date"].endswith(str(today.year)))
    lines.append(f"\nEventos deste mês: {brl(m_rev)} · Ano: <b>{brl(y_rev)}</b>")
    tg.send("\n".join(lines))

    focus_codes = state.setdefault("focus_codes", {})
    for cid, label in FOCUS_EVENTS.items():
        if cid not in current:
            continue
        txt, fresh, rows = focus_block(client, cid, label, set(focus_codes[cid]) if focus_codes.get(cid) else None)
        tg.send(txt)
        if fresh:
            tg.album(media_items(client, fresh[-10:]), f"📸 Fotos que venderam desde o último relatório ({len(fresh)})")
        if save:
            focus_codes[cid] = [sold_key(r) for r in rows]

    if not save:
        return
    state["report_snapshot"] = {"date": today.isoformat(),
                                "events": {k: {"revenue": v["revenue"], "photos": v["photos"]} for k, v in current.items()}}


def job_weekly(client, tg, state, save=True):
    current = sales_mod.fetch_sales(client)
    state["sales"] = current
    snap = state.get("weekly_snapshot", {}).get("events", {})
    rows = []
    for cid, s in current.items():
        o = snap.get(cid, {"revenue": 0, "photos": 0})
        if s["revenue"] - o["revenue"] > 0.009:
            rows.append((s["revenue"] - o["revenue"], s["photos"] - o["photos"], s))
    lines = ["🗓 <b>Resumo da semana</b>"]
    if snap:
        lines.append(f"Total: <b>{brl(sum(r[0] for r in rows))}</b> em {sum(r[1] for r in rows)} fotos")
        for dr, dp, s in sorted(rows, key=lambda x: -x[0])[:10]:
            lines.append(f"• {e(s['name'][:40])}: {brl(dr)} ({dp})")

    # Você x média nos eventos dos últimos 30 dias
    comp = []
    for cid in recent_ids(current, 30):
        avg, _ = sales_mod.fetch_average(client, cid)
        if avg:
            comp.append((current[cid]["revenue"] / avg, current[cid]))
    if comp:
        lines.append("\n<b>Você × média dos fotógrafos (últimos 30 dias)</b>")
        for ratio, s in sorted(comp, key=lambda x: -x[0]):
            icon = "🟢" if ratio >= 1.1 else ("🟡" if ratio >= 0.8 else "🔴")
            lines.append(f"{icon} {e(s['name'][:38])}: {ratio:.2f}x")
    tg.send("\n".join(lines))
    if not save:
        return
    state["weekly_snapshot"] = {"date": now().date().isoformat(),
                                "events": {k: {"revenue": v["revenue"], "photos": v["photos"]} for k, v in current.items()}}


# ============================================================ AGENDADOR

HELP = """🤖 <b>Comandos</b>
/relatorio – vendas desde o relatório das 9h + Vila
/vendas – checa vendas novas agora
/agenda – sua agenda confirmada (com sua classificação em cada evento) + o que está aguardando aprovação
/eventos – melhores eventos abertos agora, comparados com sua agenda
/semana – resumo da semana
/status – o bot está funcionando? última leitura, demora e erros
/ajuda – esta lista

Também entendo palavras soltas: "relatório", "agenda", "eventos", "vendas"."""


def job_events_now(client, tg, state):
    """/eventos: lista os melhores abertos agora, sem mexer nos alertas."""
    events = enrich(ev_mod.fetch_all(client, cache=state.setdefault("ev_details", {})), state)
    try:
        agenda = get_agenda(client, state)
    except Exception:
        agenda = {}
    mark_agenda(events, agenda)
    top = sorted([x for x in events if x["relevant"] and not x["mine"] and x["status"] in ev_mod.OPEN_STATUSES],
                 key=lambda x: (-x["score"], x.get("date") or ""))[:10]
    tg.send("🔎 <b>Melhores eventos abertos agora</b>\n\n" + ("\n\n".join(fmt_event(x) for x in top) or "Nenhum aberto."))


JOB_LABEL = {"vigia": "Vigia de eventos novos", "eventos": "Varredura completa", "vendas": "Vendas", "relatorio": "Relatório diário",
             "semana": "Resumo semanal", "painel-eventos": "Envio de eventos ao painel", "painel-contas": "Envio de vendas ao painel", "avisos": "Avisos do Aspekto OS"}


def fmt_status(client, state):
    s = state.get("saude") or {}
    lines = ["🩺 <b>Funcionamento do bot</b>"]
    for job, j in (s.get("jobs") or {}).items():
        base, _, acc = job.partition(":")
        name = JOB_LABEL.get(base, base) + (f" ({acc})" if acc else "")
        mark = "🔴" if j.get("falhas") else "🟢"
        took = f" · levou {j['ms'] / 1000:.1f}s" if j.get("ms") else ""
        lines.append(f"{mark} {e(name)}: {when_text(j.get('ok')) or 'ainda não rodou'}{took}")
        if j.get("falhas"):
            lines.append(f"      <code>{e(j.get('msg'))}</code> ({j['falhas']}x seguidas)")
    if client.throttled:
        lines.append(f"🐢 A Foco pediu para ir mais devagar {client.throttled}x nesta rodada")
    if state.get("outbox"):
        lines.append(f"📮 {len(state['outbox'])} aviso(s) na fila de reenvio")
    return "\n".join(lines)


def handle_command(text, client, tg, state):
    t = text.lower().lstrip("/").split("@")[0].strip()
    word = t.split()[0] if t else ""
    tg.typing()
    if word in ("start", "ajuda", "help", "comandos", "menu"):
        tg.send(HELP)
    elif word.startswith("relat"):
        job_sales(client, tg, state)
        job_report(client, tg, state, save=False)
    elif word.startswith("venda"):
        if not job_sales(client, tg, state):
            today = now().date().isoformat()
            items = sales_mod.fetch_confirmed(client, older_than=today)
            rev, n, orders = day_stats(items, today)
            msg = (f"Nenhuma venda nova desde a última checagem.\n📅 Hoje: <b>{brl(rev)}</b> em "
                   f"{plural(n, 'foto', 'fotos')} ({plural(orders, 'pedido', 'pedidos')})")
            if items:
                last = items[0]
                cid = sales_mod.comp_of(last["code"], state.get("sales") or {})
                name = (state.get("sales") or {}).get(cid, {}).get("name", "")
                msg += f"\n🕐 Última venda: {when_text(last['paid_at'])}" + (f" · {e(name)}" if name else "")
            tg.send(msg)
    elif word.startswith("agenda"):
        tg.send(fmt_agenda(add_rankings(client, get_agenda(client, state))))
    elif word.startswith("evento"):
        tg.send("🔎 Buscando eventos em SC, PR e RS… leva uns segundos.")
        job_events_now(client, tg, state)
    elif word.startswith("status"):
        tg.send(fmt_status(client, state))
    elif word.startswith("semana"):
        job_weekly(client, tg, state, save=False)
    else:
        tg.send("Não entendi. " + HELP)


def process_commands(client, tg, state, timeout=0):
    for text in tg.updates(timeout=timeout):
        try:
            handle_command(text, client, tg, state)
        except Exception as ex:
            tg.send(f"⚠️ Deu erro nesse comando: <code>{e(str(ex))[:300]}</code>")


def open_accounts(state, main_tg):
    """Contas extras cujo secret existe: [(conta, client, telegram, memória própria)]."""
    import os
    out = []
    for acc in config.ACCOUNTS[1:]:
        if not os.environ.get(acc["env"], "").strip():
            continue
        sub = state.setdefault("contas", {}).setdefault(acc["id"], {})
        out.append((acc, FocoClient(env=acc["env"]),
                    Telegram(sub, acc["chat_env"], prefix=f"👤 <b>{e(acc['label'])}</b>\n", fallback_chat=main_tg.chat_id), sub))
    return out


def job_panel(client, state, extras):
    """Vendas, pedidos, saldo e agenda de cada conta para o painel. Uma conta com erro não trava a outra."""
    for acc, cl, sub in [(config.ACCOUNTS[0], client, state)] + [(a, c, s) for a, c, _, s in extras]:
        if cl.expired:
            continue
        try:
            with saude.timed(state, f"painel-contas:{acc['id']}"):
                body, commit = painel.collect(cl, acc, sub)
                painel.push(body)
                commit()
        except Exception as ex:
            print("painel:", acc["id"], type(ex).__name__)
    try:
        painel.push({"tipo": "saude", "saude": dict(state.get("saude") or {}, fila=len(state.get("outbox") or []),
                                                    lento=client.throttled,
                                                    sessoes={a["id"]: not c.expired for a, c in
                                                             [(config.ACCOUNTS[0], client)] + [(x[0], x[1]) for x in extras]})})
    except Exception as ex:
        print("painel: saúde", type(ex).__name__)


def job_avisos(tg, state):
    """Avisos do Aspekto OS no Telegram, só para o chat principal. A confirmação vai na busca seguinte;
    os ids ficam na memória para não repetir se ela se perder. O conteúdo nunca vai para o log (é público)."""
    got = state.setdefault("avisos_ok", [])
    try:
        with saude.timed(state, "avisos"):
            items, err = painel.avisos(got[-200:])
            for a in items:
                if a["id"] not in got:
                    tg.send(f"📋 <b>{e(a['titulo'])}</b>\n\n{e(a['texto'].strip())}", silent=quiet())
                    got.append(a["id"])
            if err:  # só depois de entregar o resto
                raise RuntimeError(f"resumo do dia: {str(err)[:120]}")
    except Exception as ex:
        print("avisos:", type(ex).__name__)
    del got[:-200]


def job_extra(acc, client, tg, sub, state):
    """Conta extra: avisos de venda e mudanças na agenda, com o nome da conta na frente."""
    tg.flush()
    try:
        with saude.timed(state, f"vendas:{acc['id']}"):
            job_sales(client, tg, sub)
        hour = now().strftime("%Y-%m-%d-%H")
        if sub.get("agenda_hour") != hour:
            check_agenda_changes(ev_mod.fetch_agenda(client), tg, sub)
            sub["agenda_hour"] = hour
    except Exception as ex:
        print("conta extra:", acc["id"], type(ex).__name__)
    if client.expired and not sub.get("session_alerted"):
        sub["session_alerted"] = True
        tg.send(f"🔑 <b>A sessão desta conta venceu.</b> Renove o <code>{acc['env']}</code> (passo a passo no README).")
    elif client.logged:
        sub["session_alerted"] = False


PANEL_EVERY = 900  # vendas e saldo no painel: a cada 15 min (ou logo depois de uma venda)


def job_listen(client, tg, state, minutes=50, sales_every=None):
    """Fica escutando o Telegram (resposta na hora) e, a cada 3 min, checa vendas e eventos novos."""
    import time
    every = sales_every or config.WATCH_SECONDS
    extras = open_accounts(state, tg)
    end = time.time() + minutes * 60
    last_check = last_panel = 0
    while time.time() < end:
        if time.time() - last_check >= every:
            last_check = time.time()
            sold = job_auto(client, tg, state, commands=False)
            for x in extras:
                job_extra(*x, state)
            if painel.enabled():
                job_avisos(tg, state)
            if painel.enabled() and (sold or time.time() - last_panel >= PANEL_EVERY):
                last_panel = time.time()
                job_panel(client, state, extras)
            st.save(state)  # se a rodada for cancelada, o que já foi avisado não se perde
        process_commands(client, tg, state, timeout=25)


def job_auto(client, tg, state, commands=True):
    """Uma rodada. Retorna quantos pedidos novos foram avisados."""
    t = now()
    done = state.setdefault("done", {})
    today = t.date().isoformat()
    errors, error_types = [], []
    sold = 0
    tg.flush()
    if commands:
        process_commands(client, tg, state)

    def attempt(job, key, fn, *a, **kw):
        try:
            with saude.timed(state, job):
                return fn(*a, **kw), True
        except Exception as ex:  # um job com erro não derruba os outros
            errors.append(f"{key}: {ex}")
            error_types.append(f"{job}: {type(ex).__name__}")
            return None, False

    def run(job, key, fn, *a, **kw):
        if not done.get(key) and attempt(job, key, fn, *a, **kw)[1]:
            done[key] = True

    sold = attempt("vendas", "vendas", job_sales, client, tg, state)[0] or 0

    due = [h for h in config.EVENT_CHECK_HOURS if t.hour >= h]
    full_key = f"events-{today}-{due[-1]}" if due else None
    if full_key and not done.get(full_key):  # só a varredura mais recente (se reiniciar às 15h, não roda 7h..15h)
        morning = not done.get(f"morning-{today}")
        run("eventos", full_key, job_events, client, tg, state, morning=morning)
        if morning and done.get(full_key):
            done[f"morning-{today}"] = True
    elif painel.enabled() and state.get("painel_versao") != painel.VERSION and not done.get(f"painel-{today}-{t.hour}"):
        done[f"painel-{today}-{t.hour}"] = True  # no máximo uma tentativa por hora
        attempt("eventos", "eventos", job_events, client, tg, state)
    else:
        attempt("vigia", "vigia", job_watch, client, tg, state)
    if t.hour >= config.REPORT_HOUR:
        run("relatorio", f"report-{today}", job_report, client, tg, state)
        if t.weekday() == config.WEEKLY_REPORT_WEEKDAY:
            run("semana", f"weekly-{today}", job_weekly, client, tg, state)

    # esquece marcações com mais de 3 dias
    old = (t.date() - timedelta(days=3)).isoformat()
    for k in [k for k in done if k.split("-", 1)[1][:10] < old]:
        del done[k]

    if client.expired:
        if not state.get("session_alerted"):  # um aviso só, até a sessão voltar
            state["session_alerted"] = True
            tg.send("🔑 <b>A sessão da Foco venceu.</b> Estou sem ler vendas e eventos até você renovar o "
                    "<code>FOCO_COOKIE</code> (passo a passo no README).")
    elif errors:
        n = state.get("error_streak", 0) + 1
        state["error_streak"] = n
        if n in (3, 12):  # avisa se persistir, sem spam
            tg.send("⚠️ O bot está com erro nas últimas execuções:\n<code>" + e("\n".join(errors))[:1500] + "</code>")
    else:
        state["error_streak"] = 0
    if errors:
        print("ERROS:", ", ".join(error_types), "(detalhes vão pro Telegram)")
    if client.logged:
        state["session_alerted"] = False
    return sold


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "auto"
    state = st.load()
    client = FocoClient()
    tg = Telegram(state)
    try:
        if cmd == "test":
            client.login()
            s = sales_mod.fetch_sales(client)
            print(f"✅ Login OK. Vendas por evento lidas ({len(s)} eventos).")
            items = sales_mod.fetch_confirmed(client)
            print(f"✅ Pedidos confirmados: {len(items)} fotos na 1ª página")
            if items:
                cid = sales_mod.comp_of(items[0]["code"], s)
                found = sales_mod.find_sold(client, cid, [items[0]["code"]]) if cid else {}
                r = next(iter(found.values()), None)
                data = client.download(r["view"]) if r and r.get("view") else None
                print(f"✅ Foto vendida sem marca d'água: {len(data) // 1024} KB" if data else "⚠️ Não baixei a foto sem marca")
            evs = ev_mod.fetch_all(client, days_ahead=30)
            print(f"✅ Eventos OK: {len(evs)} em SC/PR/RS nos próximos 30 dias, "
                  f"{sum(1 for x in evs if x.get('photographers') or x.get('waitlist'))} com nº de fotógrafos")
            near = ev_mod.fetch_near(client)
            print(f"✅ Vigia rápido OK: {len(near)} eventos em {config.WATCH_RADIUS_KM} km")
            for acc, cl, _, _ in open_accounts(state, tg):
                cl.login()
                print(f"✅ {acc['id']}: sessão OK, {len(sales_mod.fetch_sales(cl))} eventos com venda")
            ag = ev_mod.fetch_agenda(client)
            print(f"✅ Agenda OK: {sum(1 for a in ag.values() if a['mine'] == 'inscrito')} confirmados, "
                  f"{sum(1 for a in ag.values() if a['mine'] == 'espera')} na lista de espera")
            return
        {"auto": job_auto, "listen": job_listen, "events": lambda c, t, s: job_events(c, t, s, morning=True),
         "sales": job_sales, "report": job_report, "weekly": job_weekly}[cmd](client, tg, state)
    finally:
        if cmd != "test":
            st.save(state)


if __name__ == "__main__":
    main()
