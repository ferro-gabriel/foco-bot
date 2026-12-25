"""Foco 3.0: vigia rápido, avisos sem repetir nem perder, limite de velocidade, segunda conta e painel."""
import json
import os
import sys
import unittest
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_bot as tb  # noqa: E402
import main  # noqa: E402
from foco import client as cl, events, painel, pesquisa, saude  # noqa: E402
from foco.telegram import Telegram, keyboard  # noqa: E402

GEO = {"forquilhinha/sc": {"km": 230, "min": 180}, "itajaí/sc": {"km": 50, "min": 50}, "curitiba/pr": {"km": 220, "min": 170}}


class Recorder(Telegram):
    def __init__(self, state, **kw):
        super().__init__(state, **kw)
        self.sent = []

    def send(self, text, buttons=None, silent=False):
        self.sent.append((text, buttons, silent))


def base_state():
    """Memória de quem já fez a primeira varredura e conhece os 3 eventos."""
    evs = events_list()
    return {"geo": dict(GEO), "events": {x["id"]: {"status": x["status"], "score": 5, "title": x["title"], "date": x["date"],
                                                   "told": True} for x in evs}}


def events_list():
    return tb.future_events()


class WatchTests(unittest.TestCase):
    def test_new_event_alerts_once_with_direct_link(self):
        st = base_state()
        del st["events"]["300001"]
        c, tg = tb.FakeClient(), Recorder(st)
        self.assertEqual(main.job_watch(c, tg, st), 1)
        self.assertEqual(c.detail_calls, 1)  # só o evento novo pede detalhes
        text, buttons, _ = tg.sent[0]
        self.assertIn("Evento novo", text)
        self.assertEqual(buttons[0][1], "https://www.focomarket.com.br/painel/eventos/300001")
        self.assertEqual(main.job_watch(c, tg, st), 0)
        with mock.patch.object(events, "fetch_all", lambda client, **kw: events_list()):
            main.job_events(c, tg, st)  # a varredura completa não repete o que o vigia já avisou
        self.assertEqual(sum("Evento novo" in s[0] for s in tg.sent), 1)

    def test_nothing_new_is_cheap(self):
        st = base_state()
        c, tg = tb.FakeClient(), Recorder(st)
        self.assertEqual(main.job_watch(c, tg, st), 0)
        self.assertEqual((c.detail_calls, tg.sent), (0, []))

    def test_event_that_grows_is_told_later(self):
        """Evento do PR nasce sem fotógrafos (fora do filtro) e semanas depois vira grande: antes nunca avisava."""
        ev = main.enrich([dict(events_list()[0], id="9", uf="PR", city="Curitiba", title="CORRIDA X", photographers=None,
                               waitlist=None, partnership="sem", mine=None)], {"geo": dict(GEO)})[0]
        st = {"events": {"1": {"status": "aberto", "date": None}}}
        self.assertEqual(main.triage([ev], st)[0], [])
        big = main.enrich([dict(ev, photographers=15)], {"geo": dict(GEO)})[0]
        self.assertEqual(len(main.triage([big], st)[0]), 1)
        self.assertEqual(len(main.triage([big], st)[0]), 0)

    def test_old_memory_does_not_flood(self):
        st = base_state()
        for v in st["events"].values():
            del v["told"]
        evs = main.mark_agenda(main.enrich(events_list(), st), {})
        self.assertEqual(main.triage(evs, st)[0], [])

    def test_flapping_status_alerts_once_a_day(self):
        st = base_state()
        ev = main.mark_agenda(main.enrich(events_list(), st), {})[0]
        ev["relevant"], n = True, 0
        for status in ("esgotado", "aberto", "esgotado", "aberto"):
            n += len(main.triage([dict(ev, status=status)], st)[1])
        self.assertEqual(n, 1)


class ReopenedWhileSignedTests(unittest.TestCase):
    """Vaga que reabre avisa mesmo com você inscrito, para chamar colegas."""
    def raw(self, slots, **kw):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "future.json")) as f:
            it = next(x for x in json.load(f)["items"] if x["id"] == 300001)
        return dict(it, **{"userSignedToCompetition": True, "eventSlotsAvailability": {"isEligible": False, "availableSlots": slots}, **kw})

    def watch(self, st, it):
        tg = Recorder(st)
        with mock.patch.object(events, "fetch_near", lambda c: {"300001": it}):
            main.job_watch(tb.FakeClient(), tg, st)
        return tg.sent

    def test_alerts_when_slot_reopens(self):
        st = base_state()
        st["agenda"] = {"300001": {"mine": "inscrito", "title": "X", "date": "2030-10-17"}}
        self.assertEqual(self.watch(st, self.raw(0)), [])      # esgotou: silêncio
        sent = self.watch(st, self.raw(2))
        self.assertEqual(len(sent), 1)
        self.assertIn("abriu vaga, dá para avisar os colegas", sent[0][0])
        self.assertIn("Você já está inscrito", sent[0][0])
        self.assertIn("Cadastro aberto", sent[0][0])
        self.assertEqual(sent[0][1][0][0], "Abrir na Foco")
        self.assertEqual(self.watch(st, self.raw(0)) + self.watch(st, self.raw(1)), [])  # 1 por dia

    def test_old_memory_and_signup_are_silent(self):
        st = base_state()
        st["events"]["300001"]["status"] = "inscrito"  # memória de antes desta versão
        self.assertEqual(self.watch(st, self.raw(3)), [])
        st = base_state()                              # acabou de se inscrever num evento aberto
        self.assertEqual(self.watch(st, self.raw(3)), [])

    def test_waitlist_reopens_while_pending(self):
        st = base_state()
        st["agenda"] = {"300001": {"mine": "espera", "title": "X", "date": "2030-10-17"}}
        st["events"]["300001"]["status"] = "espera_encerrada"
        sent = self.watch(st, self.raw(None, userSignedToCompetition=False, waitingListEnabled=True,
                                       waitingListDeadline="2099-01-01 10:00:00", eventSlotsAvailability=None))
        self.assertIn("abriu lista de espera, dá para avisar", sent[0][0])


class TelegramTests(unittest.TestCase):
    def tg(self, st):
        with mock.patch.dict(os.environ, {"TELEGRAM_TOKEN": "x", "DRY_RUN": "", "TELEGRAM_CHAT_ID": "1"}):
            return Telegram(st)

    def test_outbox_keeps_and_resends(self):
        st = {}
        tg = self.tg(st)
        with mock.patch("foco.telegram.requests.post", side_effect=requests.ConnectionError):
            tg.send("oi", [("Abrir", "https://x")])
        self.assertEqual(len(st["outbox"]), 1)
        good = mock.Mock(json=lambda: {"ok": True})
        with mock.patch("foco.telegram.requests.post", return_value=good) as post:
            tg.flush()
            tg.flush()
        self.assertEqual((post.call_count, st["outbox"]), (1, []))
        self.assertEqual(post.call_args.kwargs["json"]["reply_markup"], keyboard([("Abrir", "https://x")]))

    def test_timeout_is_not_resent(self):
        st = {}
        with mock.patch("foco.telegram.requests.post", side_effect=requests.ReadTimeout):
            self.tg(st).send("oi")
        self.assertFalse(st.get("outbox"))

    def test_sale_text_survives_album_failure(self):
        st = {}
        tg = self.tg(st)
        with mock.patch("foco.telegram.requests.post", side_effect=requests.ConnectionError):
            tg.album([{"data": b"x", "url": "https://t"}], "Venda nova")
        self.assertEqual(st["outbox"][0]["text"], "Venda nova")


class ClientTests(unittest.TestCase):
    def test_429_waits_and_retries(self):
        c = cl.FocoClient("PHPSESSID=a")
        slow = mock.Mock(status_code=429, headers={"Retry-After": "7"})
        fine = mock.Mock(status_code=200, headers={})
        with mock.patch.object(c.s, "get", side_effect=[slow, fine]), mock.patch("foco.client.time.sleep") as sl:
            self.assertIs(c._fetch("https://x"), fine)
        self.assertIn(mock.call(8), sl.call_args_list)
        self.assertEqual(c.throttled, 1)

    def test_second_account_uses_its_own_secret(self):
        with mock.patch.dict(os.environ, {"FOCO_COOKIE": "PHPSESSID=um", "FOCO_COOKIE_2": "PHPSESSID=dois"}):
            self.assertEqual(cl.FocoClient(env="FOCO_COOKIE_2").s.cookies.get("PHPSESSID"), "dois")
            st = {"telegram_chat_id": "1"}
            extras = main.open_accounts(st, Telegram(st))
        self.assertEqual([x[0]["id"] for x in extras], ["conta2"])
        self.assertIs(extras[0][3], st["contas"]["conta2"])  # memória separada
        with mock.patch.dict(os.environ, {"FOCO_COOKIE_2": ""}):
            self.assertEqual(main.open_accounts({}, Telegram({})), [])


class PanelTests(unittest.TestCase):
    def test_collect_has_no_buyer_or_bank_data(self):
        fake = tb.FakeClient()
        extra = {
            "event-analysis": {"conversion": {"photosUploaded": 100, "photosSold": 3, "photoRate": 3.0}, "histogram": {"hours": [{"hour": 8, "uploaded": 100, "sold": 3, "rate": 3}]}},
            "event-performance-by-competition": {"breakdowns": [{"role": "photographer", "eventPeerCount": 4, "eventAverageTotalIncome": 50.0}]},
            "photographer-dashboard/live": {"sales": {"gross": 99.0}, "recentOrders": [{"id": 1, "gross": 20.0}]},
            "photographer-events/detail": {"photographersCount": 5, "ranking": {"rank": 2, "total": 5}, "place": "Itajaí", "stateAbbreviation": "SC"},
            "painel-financeiro/saldo": {"availableAmount": 10, "bankAccount": {"holder": "FULANO", "account": "123-4"}, "upcoming": []},
            "photographer-dashboard/overview": {"level": {"currentLevel": "Avançado"}, "wallet": {"points": 1}},
            "photographer-events/performance": {"byResolution": [{"key": "alta", "total": 3}, {"key": "ultra", "total": 0}]},
            "report/transfer-history": {"items": [{"dateCreated": 1, "amount": 5, "statusLabel": "Transferido", "account": "123-4"}]},
        }
        real = fake.get_json
        fake.get_json = lambda path, params=None: next((v for k, v in extra.items() if path.endswith(k)), None) or real(path, params)
        fake.confirmed[0]["customerName"] = "FULANO"
        sub = {}
        body, commit = painel.collect(fake, {"id": "empresa", "label": "Aspekto"}, sub)
        raw = json.dumps(body)
        self.assertNotIn("FULANO", raw)
        self.assertNotIn("123-4", raw)
        self.assertEqual(body["pedidos"][0]["evento"], "269944")
        self.assertEqual(body["vendas"][0]["analise"]["bruto"], 99.0)
        self.assertNotIn("analises", sub["painel"])  # só marca como enviado depois que o painel confirma
        commit()
        self.assertEqual(len(sub["painel"]["analises"]), 2)
        self.assertIsNone(painel.collect(fake, {"id": "empresa", "label": "A"}, sub)[0]["vendas"][0]["analise"])

    def test_research_only_reports_what_the_page_says(self):
        html = ('<title>Corrida</title><a href="https://www.instagram.com/p/abc">post</a><a href="https://instagram.com/corridax">ig</a>'
                '<a href="https://t.com/inscricoes">Inscrições</a><p>Percursos de 5km, 10 KM e 21,1 km</p><script>99km</script>')
        r = pesquisa.parse_site(html, "https://x.com")
        self.assertEqual(r["instagram"], "https://instagram.com/corridax")
        self.assertEqual(r["inscricao"], "https://t.com/inscricoes")
        self.assertEqual(r["distancias"], [5.0, 10.0, 21.1])
        self.assertIsNone(r["facebook"])
        shared = pesquisa.parse_site(html, "https://www.ticketsports.com.br/e/x")
        self.assertIsNone(shared["instagram"])  # rede da plataforma não vira rede do organizador
        self.assertEqual(shared["inscricao"], "https://www.ticketsports.com.br/e/x")

    def test_health_log_groups_repeats(self):
        st = {}
        for _ in range(3):
            with self.assertRaises(ValueError), saude.timed(st, "vigia"):
                raise ValueError("x")
        self.assertEqual((len(st["saude"]["log"]), st["saude"]["log"][0]["n"], st["saude"]["jobs"]["vigia"]["falhas"]), (1, 3, 3))
        with saude.timed(st, "vigia"):
            pass
        self.assertEqual(st["saude"]["jobs"]["vigia"]["falhas"], 0)
        self.assertIn("🟢 Vigia", main.fmt_status(mock.Mock(throttled=0), st))


class SoFocoTest(unittest.TestCase):
    def test_telegram_never_asks_the_aspekto_queue(self):
        """Pedido do Gabriel (23/12/2026): no Telegram só entra coisa da Foco Radical."""
        import pathlib
        root = pathlib.Path(main.__file__).parent
        for f in [root / "main.py", *(root / "foco").glob("*.py")]:
            self.assertNotIn("avisos.php", f.read_text(encoding="utf-8"), f.name)


class DetalhesTest(unittest.TestCase):
    def test_organizer_and_briefing_reach_the_panel(self):
        c, cache = tb.FakeClient(), {}
        ev = next(x for x in events.fetch_all(c, cache=cache) if x["id"] == "300001")
        self.assertEqual((ev["organizer"], ev["org_phone"], ev["group"]), ("Fulana OP", "47900000000", "https://chat.whatsapp.com/ABC123"))
        self.assertIn("Largada 7h", ev["briefing"])
        self.assertNotIn("<", ev["briefing"])
        self.assertNotIn("briefing", cache["300001"]["d"])  # texto longo não fica na memória do bot
        self.assertEqual(painel.slim(ev)["org_phone"], "47900000000")

    def test_watch_fills_old_details_without_alerting(self):
        st = base_state()
        st["ev_details"] = {x["id"]: {"t": 9e12, "d": {}} for x in events_list()}  # memória da versão anterior
        c, tg = tb.FakeClient(), Recorder(st)
        with mock.patch.dict(os.environ, {"PAINEL_KEY": "x"}), mock.patch.object(painel, "push") as push:
            main.job_watch(c, tg, st)
            n = c.detail_calls
            main.job_watch(c, tg, st)
        self.assertEqual((n, c.detail_calls, push.call_count, tg.sent), (3, 3, 1, []))
        self.assertFalse(push.call_args[0][0]["completo"])
        self.assertNotIn("painel_versao", st)

class MesesTest(unittest.TestCase):
    def test_monthly_matches_foco_box(self):
        ov = {"monthMetrics": {"month": "2027-01"}, "monthly": [{"month": "2026-11", "commission": 100.5}],
              "level": {"months": [{"label": "Set", "sales": 1.0}, {"label": "Out", "sales": 2.0},
                                   {"label": "Nov", "sales": 300.5}, {"label": "Dez", "sales": 4.0}], "currentMonthCommission": 5.0}}
        m = painel.monthly(ov)
        self.assertEqual(m["2026-11"], {"propria": 100.5, "foco": 300.5})
        self.assertEqual([m[k]["foco"] for k in ("2026-09", "2026-10", "2026-12", "2027-01")], [1.0, 2.0, 4.0, 5.0])
        self.assertEqual(painel.monthly({}), {})


if __name__ == "__main__":
    unittest.main()
