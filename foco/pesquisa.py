"""Ficha da prova a partir do SITE OFICIAL informado na Foco: redes, inscrição e distâncias citadas.
Só guarda o que está escrito na página; nada aqui é estimado."""
import re
import time
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

TTL_DAYS = 14
UA = {"User-Agent": "Mozilla/5.0 (compatible; pesquisa-de-provas/1.0)"}
SOCIAL = {"instagram": re.compile(r"https?://(?:www\.)?instagram\.com/[A-Za-z0-9_.]+", re.I),
          "facebook": re.compile(r"https?://(?:www\.)?facebook\.com/[A-Za-z0-9_.\-/]+", re.I)}
NOT_PROFILE = re.compile(r"/(p|reel|reels|explore|sharer|share|tr|plugins|dialog)(/|\.php|$)", re.I)
# Plataformas de inscrição: as redes no rodapé são DELAS, não de quem organiza a prova
TICKETING = re.compile(r"ticket|sympla|atletis|movnow|racetop|sprinta|catarinarun|maissport|pfeventos|minhasinscricoes|"
                       r"xcmsports|dtosports|ultranocode|corridao|km\.esp|rsfpro|lmdeventos|esportivacorridas|kwevent", re.I)
KM = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,3})?)\s?k(?:m|ms)?\b", re.I)
SIGNUP = re.compile(r"inscri[çc]|inscreva", re.I)
ROUTE = re.compile(r"percurso|trajeto|altimetria", re.I)


def parse_site(html, url):
    soup = BeautifulSoup(html, "html.parser")
    out = {"site": url, "titulo": (soup.title.get_text(" ", strip=True)[:140] if soup.title else None)}
    links = [(a.get("href") or "", a.get_text(" ", strip=True)) for a in soup.find_all("a")]
    shared = bool(TICKETING.search(urlsplit(url).netloc))
    for k, rx in SOCIAL.items():
        out[k] = None if shared else next((h for h, _ in links if rx.match(h) and not NOT_PROFILE.search(urlsplit(h).path)), None)
    http = [(h, t) for h, t in links if h.startswith("http")]
    out["inscricao"] = next((h for h, t in http if SIGNUP.search(t) or SIGNUP.search(h)), None)
    if shared:
        out["inscricao"] = url
    out["percurso"] = next((h for h, t in http if ROUTE.search(t)), None)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    kms = set()
    for m in KM.findall(soup.get_text(" ", strip=True)):
        v = float(m.replace(",", "."))
        if 1 <= v <= 200:
            kms.add(v)
    out["distancias"] = sorted(kms)[:10]
    return out


def update(events, cache, limit=4):
    """Pesquisa até `limit` provas por rodada (as de maior nota primeiro). Guarda também o que falhou."""
    now = time.time()
    ids = {ev["id"] for ev in events}
    for k in [k for k in cache if k not in ids]:
        del cache[k]
    todo = [ev for ev in events if ev.get("site") and (ev.get("relevant") or ev.get("mine"))
            and now - (cache.get(ev["id"]) or {}).get("t", 0) > TTL_DAYS * 86400]
    for ev in sorted(todo, key=lambda x: -x.get("score", 0))[:limit]:
        if SOCIAL["instagram"].match(ev["site"]):  # o "site" informado é o próprio Instagram: nada a baixar
            cache[ev["id"]] = {"site": ev["site"], "instagram": ev["site"].split("?")[0], "t": now}
            continue
        rec = {"site": ev["site"], "erro": "site não abriu"}
        try:
            r = requests.get(ev["site"], headers=UA, timeout=15)
            if r.ok and "html" in r.headers.get("content-type", ""):
                rec = parse_site(r.text[:1_500_000], ev["site"])
        except requests.RequestException:
            pass
        cache[ev["id"]] = dict(rec, t=now)
    return cache
