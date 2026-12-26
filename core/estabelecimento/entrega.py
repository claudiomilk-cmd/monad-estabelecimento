# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Entregas pela rede MONAD (26/12/2026). A loja procura a rede; a rede nunca entra na loja.

A carteira do dono autoriza a chave desta ponte, que só pode: mostrar os produtos à venda na entrega, ler os pedidos da própria loja, confirmar,
dar por pronto e cancelar (o cliente recebe tudo de volta). Ela não move dinheiro nem mexe na carteira.
Não há fila de avisos para se perder: a cada volta compara-se a situação dos dois lados e corrige-se a diferença; repetir não faz mal.
O endereço da rede muda; o de agora vem assinado, e só vale com a assinatura da chave abaixo.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from urllib.parse import urlsplit

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from core.estabelecimento.casa import Casa, Recusado

SEMENTE = "https://ntfy.sh/monad-semente-d2b1a57d39c75809/json?poll=1&since=24h"
CHAVES = {"d2b1a57d39c75809": "dc3a1982bbcc654413ed2fbb58852f395311861384894d9c02468cb4f9cb6618"}
CADA = 10                                  # segundos entre as voltas; sem rede, espera cada vez mais, até ESPERA
ESPERA = 120
_s = requests.Session()
_s.trust_env = False
_s.headers["User-Agent"] = "monad-loja/1"
_trava = threading.Lock()                  # uma volta de cada vez neste servidor


def texto(n: int, corpo: bytes) -> bytes:
    return f"monad-ponte-1\n{n}\n{hashlib.sha256(corpo).hexdigest()}".encode()


def texto_da_ligacao(carteira: str, casa: str) -> bytes:
    return f"monad-ponte-ligar-1\n{carteira}\n{casa}".encode()


def id_na_rede(carteira: str, casa: str, item: int) -> str:
    """O mesmo produto tem sempre o mesmo número na rede, sem precisar guardar uma lista."""
    return str(uuid.uuid5(uuid.NAMESPACE_OID, f"monad-ponte:{carteira}:{casa}:{item}"))


def achar_rede(pedir=None) -> str | None:
    """O endereço atual, do aviso mais novo com assinatura válida. MONAD_REDE troca por outro (testes)."""
    if os.environ.get("MONAD_REDE"):
        return os.environ["MONAD_REDE"].rstrip("/")
    melhor = (0, None)
    r = (pedir or (lambda u: _s.get(u, timeout=20)))(SEMENTE)
    for linha in r.text[-400_000:].splitlines():
        try:
            e = json.loads(json.loads(linha)["message"])
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(CHAVES[e["k"]])).verify(base64.b64decode(e["s"]), e["p"].encode())
            d = json.loads(e["p"])
            u = urlsplit(d["url"])
            if d["app"] == "MONAD" and u.scheme == "https" and u.hostname and int(d["ts"]) > melhor[0]:
                melhor = (int(d["ts"]), d["url"].rstrip("/"))
        except (ValueError, KeyError, TypeError, AttributeError, InvalidSignature):
            continue
    return melhor[1]


class Ponte:
    def __init__(self, casa: Casa, loja: str, enviar=None):
        self.casa, self.loja, self._enviar = casa, loja, enviar or self._pela_internet

    # ── a chave e a situação, guardadas com a loja ──────────────────────────
    def _d(self) -> dict:
        r = self.casa._ler("SELECT valor FROM negocio WHERE chave='_ponte'")
        return json.loads(r[0]["valor"]) if r else {}

    def _gravar(self, **muda) -> dict:
        with self.casa._mexer() as c:
            r = c.execute("SELECT valor FROM negocio WHERE chave='_ponte'").fetchone()
            d = {**(json.loads(r[0]) if r else {}), **muda}
            c.execute("INSERT INTO negocio VALUES('_ponte',?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (json.dumps(d),))
        return d

    def situacao(self) -> dict:
        d = self._d()
        return {k: d.get(k) or p for k, p in (("ligada", False), ("nome", ""), ("carteira", ""), ("visto", 0), ("erro", ""), ("fora", 0))}

    def preparar(self, carteira: str) -> dict:
        """Chave nova para esta carteira. Só passa a valer quando a rede aceitar e o app chamar ligar()."""
        if not isinstance(carteira, str) or not 5 <= len(carteira) <= 120 or not carteira.isascii() or not carteira.replace("_", "").isalnum():
            raise Recusado("pedido inválido")
        k = Ed25519PrivateKey.generate()
        self._gravar(semente=k.private_bytes_raw().hex(), carteira=carteira, ligada=False, erro="")
        return {"pub": k.public_key().public_bytes_raw().hex(), "prova": k.sign(texto_da_ligacao(carteira, self.loja)).hex(), "casa": self.loja}

    def ligar(self, nome: str) -> dict:
        if not self._d().get("semente"):
            raise Recusado("pedido inválido")
        self._gravar(ligada=True, nome=str(nome or "")[:80], erro="")
        return self.situacao()

    def desligar(self) -> dict:
        self._gravar(ligada=False, semente="", erro="")
        return self.situacao()

    # ── conversa ────────────────────────────────────────────────────────────
    def _pela_internet(self, corpo: bytes, cab: str) -> tuple[int, dict]:
        for _ in range(2):
            rede = self._d().get("rede")
            if not rede:
                rede = achar_rede()
                if not rede:
                    raise ConnectionError("rede não encontrada")
                self._gravar(rede=rede)
            try:
                r = _s.post(f"{rede}/api/delivery/ponte/sincronizar", data=corpo, timeout=20, allow_redirects=False,
                            headers={"Content-Type": "application/json", "X-Ponte": cab})
                d = r.json()
                if r.status_code < 500 and isinstance(d, dict) and "ponte" in d:
                    return r.status_code, d
            except (requests.RequestException, ValueError):
                pass
            self._gravar(rede="")                              # mudou de endereço: procura o de agora e tenta mais uma vez
        raise ConnectionError("rede não respondeu")

    def _falar(self, **corpo) -> dict:
        d = self._d()
        n = max(int(d.get("n") or 0) + 1, int(time.time() * 1000))
        self._gravar(n=n)                                      # o número nunca se repete, nem se o relógio voltar
        b = json.dumps(corpo, ensure_ascii=False, separators=(",", ":")).encode()
        k = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(d["semente"]))
        cod, r = self._enviar(b, f"{k.public_key().public_bytes_raw().hex()}.{n}.{k.sign(texto(n, b)).hex()}")
        if cod == 403:                                         # a carteira do dono desligou esta ponte
            self._gravar(ligada=False, erro="recusada")
            raise Recusado("ponte recusada")
        if cod != 200 or not isinstance(r.get("pedidos"), list):
            raise ConnectionError(str(r.get("erro") or cod))
        return r

    def _produtos(self, carteira: str) -> list[dict]:
        return [{"id": id_na_rede(carteira, self.loja, x["id"]), "nome": x["nome"], "descricao": x["descricao"], "categoria": x["categoria"],
                 "alergenicos": x["alergenicos"], "preco": x["mnda"], "tem": not x["acabou"]} for x in self.casa.cardapio("entrega") if x["mnda"] > 0]

    def volta(self) -> dict:
        """Uma volta: mostra o cardápio, recebe pedidos, acerta os dois lados."""
        with _trava:
            d = self._d()
            if not d.get("ligada"):
                return {}
            prods = self._produtos(d["carteira"])
            marca = hashlib.sha256(json.dumps(prods, sort_keys=True).encode()).hexdigest()
            base = {"casa": self.loja, "aberta": self.casa.negocio()["aberta"] == "sim", "marca": marca}
            r = self._falar(**base)
            if r.get("quer_produtos"):
                r = self._falar(**base, produtos=prods)
            fora = 0
            for _ in range(2):                                 # a segunda vez confere o que a primeira pediu
                acoes, fora = self._acertar(r["pedidos"], d["carteira"])
                if not acoes:
                    break
                r = self._falar(**base, acoes=acoes)
            self._gravar(visto=time.time(), erro="", fora=fora)
            return r

    def _acertar(self, pedidos: list, carteira: str) -> tuple[list, int]:
        """Traz para a loja o que mudou na rede e devolve o que a rede precisa saber."""
        meus = {id_na_rede(carteira, self.loja, x["id"]): x["id"] for x in self.casa._ler("SELECT id FROM item")}
        acoes, fora = [], 0
        for p in pedidos:
            rid, st = str(p.get("id") or "")[:60], p.get("status")
            local = self.casa.da_rede(rid)
            if not local:
                if st not in ("pendente", "confirmado"):
                    continue
                itens = [{"item": meus.get(i.get("produto_id")), "qtd": i.get("qtd")} for i in p.get("itens") or []]
                if not itens or any(i["item"] is None for i in itens):
                    fora += 1                                  # produto cadastrado direto no app: o dono cuida por lá
                    continue
                try:
                    itens[0]["obs"] = str(p.get("recado") or "")[:1000]
                    self.casa.pedir(f"entrega:{rid}", "entrega", itens, confirmado=st == "confirmado", rede=rid)
                except Recusado as e:                          # acabou, saiu do cardápio, grande demais: devolve o dinheiro já
                    acoes.append({"pedido": rid, "acao": "cancelar", "motivo": str(e)[:120]})
                continue
            est = self.casa.rede_mudou(rid, st, p.get("quer_cancelar") is True)
            if est == "cancelado" and st in ("pendente", "confirmado", "pronto"):
                acoes.append({"pedido": rid, "acao": "cancelar", "motivo": ""})
            elif est in ("aceito", "preparando", "pronto", "entregue") and st == "pendente":
                acoes.append({"pedido": rid, "acao": "confirmar"})
            elif est in ("pronto", "entregue") and st == "confirmado":
                acoes.append({"pedido": rid, "acao": "pronto"})
        return acoes, fora


def cuidar(cartorio, parar: threading.Event | None = None) -> None:
    """Dá as voltas de todas as lojas deste servidor, para sempre. Falha de uma não para as outras."""
    parar = parar or threading.Event()
    quando: dict[str, tuple[float, float]] = {}
    while not parar.wait(1):
        for i in cartorio.todas():
            em, passo = quando.get(i, (0, CADA))
            if time.time() < em:
                continue
            try:
                Ponte(cartorio.abrir(i), i).volta()
                passo = CADA
            except (Recusado, ConnectionError, requests.RequestException, sqlite3.OperationalError) as e:
                passo = min(ESPERA, passo * 2)
                try:
                    p = Ponte(cartorio.abrir(i), i)
                    if p.situacao()["ligada"]:
                        p._gravar(erro="sem rede")
                except sqlite3.OperationalError:
                    pass
                print(f"entregas pela rede: {e}", file=sys.stderr, flush=True)
            except Exception as e:                             # defeito nosso: aparece no registro e a loja segue
                passo = ESPERA
                print(f"!! entregas pela rede: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            quando[i] = (time.time() + passo, passo)
