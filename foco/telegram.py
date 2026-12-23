"""Envio para o Telegram. Sem token configurado, só imprime no terminal (modo teste)."""
import html
import json
import os
import re
import time

import requests

API = "https://api.telegram.org/bot{token}/{method}"


MAX_OUTBOX = 40


def keyboard(buttons):
    """[("texto", "https://..."), ...] → botões de link, um por linha."""
    rows = [[{"text": b[0], "url": b[1]}] for b in buttons or [] if b[1]]
    return {"inline_keyboard": rows} if rows else None


class Telegram:
    def __init__(self, state, chat_env="TELEGRAM_CHAT_ID", prefix="", fallback_chat=None):
        self.token = os.environ.get("TELEGRAM_TOKEN", "").strip()
        self.state = state
        self.prefix = prefix  # nome da conta, quando há mais de uma no mesmo chat
        self.chat_id = os.environ.get(chat_env, "").strip() or state.get("telegram_chat_id") or fallback_chat
        self.dry = not self.token or os.environ.get("DRY_RUN") == "1"

    def _call(self, method, **payload):
        """Nunca levanta exceção: devolve {"ok": False, "retry": True} quando vale tentar de novo depois."""
        data = {"ok": False}
        for _ in range(2):
            try:
                data = requests.post(API.format(token=self.token, method=method), json=payload, timeout=30).json()
            except requests.ReadTimeout:
                return {"ok": False, "description": "sem resposta"}  # pode ter chegado: não repete
            except (requests.RequestException, ValueError):
                return {"ok": False, "retry": True, "description": "Telegram fora do ar"}
            if data.get("ok") or data.get("error_code") != 429:
                break
            time.sleep(min(60, data.get("parameters", {}).get("retry_after", 5)))
        if not data.get("ok") and (data.get("error_code") or 0) in (429, 500, 502, 503, 504):
            data["retry"] = True
        return data

    def _deliver(self, payload):
        out = self._call("sendMessage", **payload)
        if not out.get("ok") and out.get("error_code") == 400 and payload.get("parse_mode"):
            # texto que o Telegram não aceitou formatado: manda sem formatação em vez de perder o aviso
            plain = {k: v for k, v in payload.items() if k != "parse_mode"}
            plain["text"] = html.unescape(re.sub(r"<[^>]+>", "", payload["text"]))
            out = self._call("sendMessage", **plain)
        return out

    def flush(self):
        """Reenvia o que não saiu (Telegram fora do ar), na ordem."""
        box = self.state.get("outbox") or []
        while box and not self.dry:
            if self._deliver(box[0]).get("retry"):
                break
            box.pop(0)

    def _upload(self, method, data, files):
        url = API.format(token=self.token, method=method)
        for _ in range(2):
            try:
                r = requests.post(url, data=data, files=files, timeout=180)
                out = r.json()
            except (requests.RequestException, ValueError) as ex:
                out = {"ok": False, "description": str(ex)}
            if not out.get("ok") and out.get("error_code") == 429:
                time.sleep(out.get("parameters", {}).get("retry_after", 5))
                continue
            return out
        return out

    def ensure_chat(self):
        """Descobre o chat_id sozinho: basta mandar qualquer mensagem pro bot uma vez."""
        if self.dry or self.chat_id:
            return True
        data = self._call("getUpdates")
        for upd in reversed(data.get("result", [])):
            msg = upd.get("message") or upd.get("my_chat_member") or {}
            chat = msg.get("chat")
            if chat:
                self.chat_id = str(chat["id"])
                self.state["telegram_chat_id"] = self.chat_id
                self.send("✅ Bot da Foco conectado! A partir de agora você recebe eventos, vendas e relatórios aqui.")
                return True
        print("⚠️  Telegram: mande um 'oi' para o seu bot para ele descobrir seu chat.")
        return False

    def updates(self, timeout=0):
        """Mensagens novas que você mandou pro bot (comandos)."""
        if self.dry:
            return []
        offset = self.state.get("tg_offset", 0)
        try:
            r = requests.post(API.format(token=self.token, method="getUpdates"),
                              json={"offset": offset, "timeout": timeout, "allowed_updates": ["message"]},
                              timeout=timeout + 15)
            data = r.json().get("result", [])
        except requests.RequestException:
            return []
        msgs = []
        for upd in data:
            self.state["tg_offset"] = upd["update_id"] + 1
            msg = upd.get("message") or {}
            chat = str((msg.get("chat") or {}).get("id", ""))
            if not self.chat_id and chat:
                self.chat_id = chat
                self.state["telegram_chat_id"] = chat
            if chat and chat == str(self.chat_id) and msg.get("text"):
                msgs.append(msg["text"].strip())
        return msgs

    def typing(self):
        if not self.dry and self.chat_id:
            self._call("sendChatAction", chat_id=self.chat_id, action="typing")

    def send(self, text, buttons=None, silent=False):
        text = self.prefix + text
        if self.dry:
            print("\n" + "=" * 60 + "\n" + text + "".join(f"\n[{b[0]}] {b[1]}" for b in buttons or [] if b[1]))
            return
        if not self.ensure_chat():
            return
        # Telegram aceita até 4096 caracteres por mensagem
        while text:
            chunk, text = text[:4000], text[4000:]
            if text:
                cut = chunk.rfind("\n\n")
                if cut > 1000:
                    text = chunk[cut:] + text
                    chunk = chunk[:cut]
            payload = {"chat_id": self.chat_id, "text": chunk, "parse_mode": "HTML", "disable_web_page_preview": True}
            if silent:
                payload["disable_notification"] = True
            if buttons and not text:  # botões na última parte
                payload["reply_markup"] = keyboard(buttons)
            if self._deliver(payload).get("retry"):
                box = self.state.setdefault("outbox", [])
                box.append(payload)
                del box[:-MAX_OUTBOX]

    def photos(self, urls, caption=None):
        urls = [u for u in urls if u][:10]
        if not urls:
            return
        if self.dry:
            print(f"[{len(urls)} fotos] {caption or ''}\n  " + "\n  ".join(urls))
            return
        if not self.ensure_chat():
            return
        media = [{"type": "photo", "media": u} for u in urls]
        if caption:
            media[0]["caption"] = caption
            media[0]["parse_mode"] = "HTML"
        if len(media) == 1:
            return self._call("sendPhoto", chat_id=self.chat_id, photo=urls[0], caption=caption or "", parse_mode="HTML")
        else:
            return self._call("sendMediaGroup", chat_id=self.chat_id, media=media)

    def album(self, items, caption=None):
        """Álbum com arquivos baixados do painel (fotos sem marca d'água / vídeos).
        items: [{"data": bytes|None, "url": miniatura pública (plano B), "video": bool}]"""
        items = [i for i in items if i.get("data") or i.get("url")][:10]
        caption = (self.prefix + (caption or ""))[:1024]
        if not items:
            if caption:
                self.send(caption[len(self.prefix):])
            return
        if self.dry:
            kinds = ["vídeo" if i.get("video") and i.get("data") else ("sem marca" if i.get("data") else "miniatura")
                     for i in items]
            print(f"[{len(items)} arquivos: {', '.join(kinds)}] {caption}")
            return
        if not self.ensure_chat():
            return
        media, files = [], {}
        for n, it in enumerate(items):
            kind = "video" if it.get("video") and it.get("data") else "photo"
            if it.get("data"):
                name = f"f{n}"
                files[name] = (f"{name}.{'mp4' if kind == 'video' else 'jpg'}", it["data"],
                               "video/mp4" if kind == "video" else "image/jpeg")
                media.append({"type": kind, "media": f"attach://{name}"})
            else:
                media.append({"type": "photo", "media": it["url"]})
        if caption:
            media[0].update(caption=caption, parse_mode="HTML")
        if len(media) == 1:
            m = media[0]
            method = "sendVideo" if m["type"] == "video" else "sendPhoto"
            field = "video" if m["type"] == "video" else "photo"
            data = {"chat_id": self.chat_id, "caption": caption, "parse_mode": "HTML"}
            if files:
                out = self._upload(method, data, {field: next(iter(files.values()))})
            else:
                out = self._call(method, chat_id=self.chat_id, caption=caption, parse_mode="HTML", **{field: m["media"]})
        else:
            out = self._upload("sendMediaGroup", {"chat_id": self.chat_id, "media": json.dumps(media)}, files)
        if not out.get("ok"):
            # foto recusada (tamanho/formato): manda pelo menos o texto e as miniaturas
            print("Telegram recusou o álbum:", (out.get("description") or "")[:200])
            thumbs = [i["url"] for i in items if i.get("url")]
            sent = self.photos(thumbs, caption) if thumbs else None
            if caption and not (sent or {}).get("ok"):  # nem as miniaturas: o texto vai (ou entra na fila)
                self.send(caption[len(self.prefix):])
