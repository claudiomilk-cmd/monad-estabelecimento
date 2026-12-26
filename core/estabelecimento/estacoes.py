# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Estações: os aparelhos que trabalham para a loja, cada um só com a função que o comerciante deu (26/12/2026).

  • a chave nasce dentro do aparelho e nunca sai dele; o servidor guarda só a parte pública (Ed25519);
  • entra por convite do dono, que vale uma vez e por 10 minutos: foto antiga do QR não serve;
  • cada pedido vai assinado, para esta loja, e vale uma vez;
  • o que não está permitido é negado, também quando a ação é nova e ninguém pensou nela;
  • tudo que muda alguma coisa fica no diário, encadeado: tirar ou trocar uma linha aparece na conferência.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from core.estabelecimento.casa import Casa, Recusado

CONVITE = 600                              # segundos
FOLGA = 300
PERMISSOES = ("vender", "pedidos", "preparar", "contas", "produtos", "precos", "estoque_ver", "entrada", "perdas", "resultado")
MODELOS = {
    "balcao": ("vender", "pedidos", "contas"),
    "cozinha": ("preparar",),
    "garcom": ("vender", "pedidos", "contas"),
    "estoque": ("estoque_ver", "entrada", "produtos"),
    "gerente": PERMISSOES,
}
_ESQUEMA = """
CREATE TABLE IF NOT EXISTS funcao(nome TEXT PRIMARY KEY, pode TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS convite(id TEXT PRIMARY KEY, codigo TEXT NOT NULL, nome TEXT NOT NULL, funcao TEXT NOT NULL,
  vence REAL NOT NULL);
CREATE TABLE IF NOT EXISTS estacao(id TEXT PRIMARY KEY, nome TEXT NOT NULL, funcao TEXT NOT NULL REFERENCES funcao(nome), pub TEXT NOT NULL UNIQUE,
  criada REAL NOT NULL, revogada REAL);
CREATE TABLE IF NOT EXISTS diario(n INTEGER PRIMARY KEY, ts REAL NOT NULL, quem TEXT NOT NULL, acao TEXT NOT NULL, alvo TEXT NOT NULL, elo TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS dia_fixo BEFORE UPDATE ON diario BEGIN SELECT RAISE(ABORT,'o diario nao muda'); END;
CREATE TRIGGER IF NOT EXISTS dia_fica BEFORE DELETE ON diario BEGIN SELECT RAISE(ABORT,'o diario nao apaga'); END;
"""


def texto(loja: str, metodo: str, caminho: str, corpo: bytes, ts: int, nonce: str) -> bytes:
    """O que a estação assina. A loja entra no texto: assinatura para uma não serve em outra."""
    return "\n".join(("monad-estacao-1", loja, metodo.upper(), caminho, str(ts), nonce, hashlib.sha256(corpo).hexdigest())).encode()


def texto_da_entrada(loja: str, pub: str) -> bytes:
    return "\n".join(("monad-estacao-entrada-1", loja, pub)).encode()


def id_do_convite(codigo: str) -> str:
    return hashlib.sha256(codigo.encode()).hexdigest()[:16]


def prova(codigo: str, loja: str, pub: str) -> str:
    """O convite não passa pela rede: vai só esta prova, que serve para uma chave e uma loja."""
    return hmac.new(codigo.encode(), texto_da_entrada(loja, pub), hashlib.sha256).hexdigest()


def _vale(pub: str, assinatura: str, dados: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub)).verify(bytes.fromhex(assinatura), dados)
        return True
    except (InvalidSignature, ValueError):
        return False


def _nome(v) -> str:
    if not isinstance(v, str) or not 1 <= len(v.strip()) <= 30 or not v.strip().isprintable():
        raise Recusado("nome inválido")
    return v.strip()


def _elo(antes: str, *campos) -> str:
    return hashlib.sha256(json.dumps([antes, *campos], ensure_ascii=False).encode()).hexdigest()


class Estacoes:
    def __init__(self, casa: Casa, loja: str):
        self.casa, self.loja = casa, loja
        self.usados: dict[str, float] = {}
        self.nasci, self.m = time.time(), threading.Lock()
        c = casa._abrir()
        try:
            c.executescript(_ESQUEMA)
        finally:
            c.close()

    # ── o dono organiza ─────────────────────────────────────────────────────
    def funcao(self, nome: str, pode) -> dict:
        """Cria ou muda. Vale na hora para todas as estações com essa função."""
        nome = _nome(nome)
        if not isinstance(pode, (list, tuple)) or not pode or not all(isinstance(p, str) and p in PERMISSOES for p in pode):
            raise Recusado("permissão inválida")
        pode = [p for p in PERMISSOES if p in pode]
        with self.casa._mexer() as c:
            c.execute("INSERT INTO funcao VALUES(?,?) ON CONFLICT(nome) DO UPDATE SET pode=excluded.pode", (nome, json.dumps(pode)))
            self._anotar(c, "dono", "funcao", f"{nome}: {', '.join(pode)}")
        return {"nome": nome, "pode": pode}

    def convidar(self, nome: str, funcao: str) -> str:
        nome = _nome(nome)
        codigo = secrets.token_urlsafe(24)
        with self.casa._mexer() as c:
            if not isinstance(funcao, str) or not c.execute("SELECT 1 FROM funcao WHERE nome=?", (funcao,)).fetchone():
                raise Recusado("função não encontrada")
            if c.execute("SELECT 1 FROM estacao WHERE nome=? AND revogada IS NULL", (nome,)).fetchone():
                raise Recusado("já existe uma estação com esse nome")
            c.execute("DELETE FROM convite WHERE vence<? OR nome=?", (time.time(), nome))
            c.execute("INSERT INTO convite VALUES(?,?,?,?,?)", (id_do_convite(codigo), codigo, nome, funcao, time.time() + CONVITE))
            self._anotar(c, "dono", "convite", f"{nome} ({funcao})")
        return codigo

    def revogar(self, i: str) -> bool:
        with self.casa._mexer() as c:
            r = c.execute("SELECT nome FROM estacao WHERE id=? AND revogada IS NULL", (i,)).fetchone()
            if r:
                c.execute("UPDATE estacao SET revogada=? WHERE id=?", (time.time(), i))
                self._anotar(c, "dono", "revogar", r["nome"])
            return bool(r)

    def lista(self) -> dict:
        return {"funcoes": [{"nome": r["nome"], "pode": json.loads(r["pode"])} for r in self.casa._ler("SELECT * FROM funcao ORDER BY nome")],
                "estacoes": self.casa._ler("SELECT id,nome,funcao,criada FROM estacao WHERE revogada IS NULL ORDER BY nome"),
                "modelos": {k: list(v) for k, v in MODELOS.items()}, "permissoes": list(PERMISSOES)}

    # ── a estação entra e prova quem é ──────────────────────────────────────
    def entrar(self, convite, pub, prova_, assinatura) -> dict:
        """convite = id_do_convite. A estação prova que leu o convite e que tem a chave que está cadastrando."""
        ruim = Recusado("convite inválido ou vencido: peça outro ao dono")
        if not all(isinstance(x, str) and x.isascii() for x in (convite, pub, prova_, assinatura)) or not re.fullmatch(r"[0-9a-f]{64}", pub) \
                or not _vale(pub, assinatura, texto_da_entrada(self.loja, pub)):
            raise ruim
        with self.casa._mexer() as c:
            v = c.execute("SELECT * FROM convite WHERE id=? AND vence>=?", (convite, time.time())).fetchone()
            if not v or not hmac.compare_digest(prova(v["codigo"], self.loja, pub), prova_) \
                    or c.execute("SELECT 1 FROM estacao WHERE pub=?", (pub,)).fetchone():
                raise ruim
            c.execute("DELETE FROM convite WHERE id=?", (convite,))
            i = secrets.token_hex(8)
            c.execute("INSERT INTO estacao VALUES(?,?,?,?,?,NULL)", (i, v["nome"], v["funcao"], pub, time.time()))
            self._anotar(c, v["nome"], "entrou", v["funcao"])
        return {"estacao": i, "nome": v["nome"], "funcao": v["funcao"]}

    def quem(self, cabecalho: str, metodo: str, caminho: str, corpo: bytes) -> tuple[dict | None, bool]:
        """(estação com o que pode agora, relógio errado). O banco é consultado a cada pedido: revogar vale no próximo toque."""
        m = re.fullmatch(r"([0-9a-f]{16})\.(\d{10})\.([A-Za-z0-9_-]{16,64})\.([0-9a-f]{128})", cabecalho or "", re.ASCII)
        if not m:
            return None, False
        r = self.casa._ler("SELECT e.id,e.nome,e.funcao,e.pub,f.pode FROM estacao e JOIN funcao f ON f.nome=e.funcao "
                           "WHERE e.id=? AND e.revogada IS NULL", m[1])
        ts, nonce, agora = int(m[2]), m[3], time.time()
        if not r or not _vale(r[0]["pub"], m[4], texto(self.loja, metodo, caminho, corpo, ts, nonce)):
            return None, False
        if abs(agora - ts) > FOLGA or ts < int(self.nasci):        # a lista de usados não sobrevive ao reinício
            return None, True
        with self.m:
            if len(self.usados) > 5000:
                self.usados = {k: v for k, v in self.usados.items() if v > agora - 2 * FOLGA}
            if (k := m[1] + nonce) in self.usados:
                return None, False
            self.usados[k] = agora
        return {"id": r[0]["id"], "nome": r[0]["nome"], "funcao": r[0]["funcao"], "pode": set(json.loads(r[0]["pode"]))}, False

    # ── diário ──────────────────────────────────────────────────────────────
    @staticmethod
    def _anotar(c, quem: str, acao: str, alvo: str) -> None:
        u = c.execute("SELECT elo FROM diario ORDER BY n DESC LIMIT 1").fetchone()
        ts, alvo = round(time.time(), 3), str(alvo)[:300]
        c.execute("INSERT INTO diario(ts,quem,acao,alvo,elo) VALUES(?,?,?,?,?)", (ts, quem, acao, alvo, _elo(u[0] if u else "", ts, quem, acao, alvo)))

    def anotar(self, quem: str, acao: str, alvo: str = "") -> None:
        with self.casa._mexer() as c:
            self._anotar(c, quem, acao, alvo)

    def diario(self, quantos: int = 200) -> dict:
        """As últimas linhas e se a corrente inteira confere. O último elo, anotado fora daqui, também denuncia corte no fim."""
        antes, inteiro, ultimo = "", True, 0
        linhas = self.casa._ler("SELECT * FROM diario ORDER BY n")
        for x in linhas:
            if x["n"] != ultimo + 1 or x["elo"] != _elo(antes, x["ts"], x["quem"], x["acao"], x["alvo"]):
                inteiro = False
            antes, ultimo = x["elo"], x["n"]
        return {"inteiro": inteiro, "elo": antes, "linhas": [{k: x[k] for k in ("n", "ts", "quem", "acao", "alvo")} for x in linhas[-quantos:]][::-1]}
