# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""As portas do estabelecimento na internet (26/12/2026, etapa 2). Três públicos, cada um com a sua chave:

  • cliente: chave da mesa (no QR) + um número sorteado no aparelho, que separa os pedidos dele dos de quem usou a mesa antes;
  • equipe: chave do aparelho, com papel (cozinha, salão, caixa);
  • dono: a carteira que ASSINOU o pedido, dada por quem monta as portas (`carteira()`); nunca a que o corpo diz ser.
As chaves viajam em cabeçalho e, no endereço, só depois do "#": não ficam em registro de servidor.
"""
from __future__ import annotations

import re
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from flask import Blueprint, jsonify, request, send_from_directory

from core.estabelecimento import codigos, imposto, pesquisa
from core.estabelecimento.casa import CANAIS, PAPEIS, Casa, Recusado
from core.estabelecimento.frases import dizer

WEB = Path(__file__).with_name("web")
_ID = re.compile(r"[a-z0-9]{12}")
_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'")


class Cartorio:
    """Qual carteira é dona de qual casa."""

    def __init__(self, pasta: str | Path):
        self.pasta = Path(pasta)
        self.pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._casas: dict[str, Casa] = {}
        self._m = threading.Lock()
        with self._indice() as c:
            c.execute("CREATE TABLE IF NOT EXISTS casa(id TEXT PRIMARY KEY, dono TEXT NOT NULL, ts REAL NOT NULL)")

    @contextmanager
    def _indice(self):
        c = sqlite3.connect(self.pasta / "indice.db", timeout=30)
        try:
            with c:
                yield c
        finally:
            c.close()                                      # no Windows, arquivo aberto não pode ser trocado

    def criar(self, dono: str, **negocio) -> str:
        if not dono or len(self.do_dono(dono)) >= 20:
            raise Recusado("limite de casas por carteira")
        i = "".join(secrets.choice("abcdefghijkmnpqrstuvwxyz23456789") for _ in range(12))
        Casa(self.pasta / f"{i}.db").negocio(**negocio)
        with self._indice() as c:
            c.execute("INSERT INTO casa VALUES(?,?,?)", (i, dono, time.time()))
        return i

    def do_dono(self, dono: str) -> list[str]:
        with self._indice() as c:
            return [r[0] for r in c.execute("SELECT id FROM casa WHERE dono=? ORDER BY ts", (dono,))]

    def abrir(self, i: str) -> Casa | None:
        if not isinstance(i, str) or not _ID.fullmatch(i) or not (self.pasta / f"{i}.db").is_file():
            return None
        with self._m:
            if i not in self._casas:
                self._casas[i] = Casa(self.pasta / f"{i}.db")
            return self._casas[i]


class Freio:
    """No máximo n por minuto para cada chave."""

    def __init__(self, n: int):
        self.n, self.v, self.m = n, {}, threading.Lock()

    def passou(self, k: str) -> bool:
        agora = time.time()
        with self.m:
            if len(self.v) > 20000:
                self.v = {a: b for a, b in self.v.items() if b and b[-1] > agora - 60}
            u = [t for t in self.v.get(k, ()) if t > agora - 60]
            if len(u) < self.n:
                u.append(agora)
                self.v[k] = u
                return False
            self.v[k] = u
            return True


def portas(pasta: str | Path, carteira, ip=lambda: request.remote_addr or "", casas_novas: bool = True) -> Blueprint:
    """casas_novas=False: atende as casas que já existem, mas não abre outras (a rede não guarda os dados das lojas)."""
    bp = Blueprint("casa", __name__)
    cart = Cartorio(pasta)
    bp.cartorio = cart
    por_aparelho, leituras, por_mesa, erradas, buscas = Freio(60), Freio(900), Freio(30), Freio(30), Freio(15)

    def nao(msg: str, cod: int = 400):
        return jsonify({"ok": False, "erro": dizer(msg, request.headers.get("X-Casa-Idioma") or request.headers.get("Accept-Language", "pt"))}), cod

    @bp.errorhandler(Recusado)
    def _recusado(e):
        return nao(str(e))

    @bp.errorhandler(sqlite3.IntegrityError)
    @bp.errorhandler(sqlite3.ProgrammingError)             # tipo que não cabe (lista no lugar de número)
    @bp.errorhandler(OverflowError)
    def _repetido(_e):
        return nao("já existe ou não combina com o que está cadastrado")

    def corpo() -> dict:
        d = request.get_json(silent=True)
        return d if isinstance(d, dict) else {}

    def entrar(cabecalho: str):
        """(casa, {"papel","nome"}) da chave "casa.chave", ou None."""
        i, _, chave = request.headers.get(cabecalho, "").partition(".")
        casa = cart.abrir(i)
        q = casa.quem_e(chave) if casa else None
        return (casa, q, i) if q else None

    # ── páginas ─────────────────────────────────────────────────────────────
    def pagina(nome: str):
        r = send_from_directory(WEB, nome)
        r.headers["Content-Security-Policy"] = _CSP
        return r

    bp.add_url_rule("/mesa", "pagina_mesa", lambda: pagina("mesa.html"))
    bp.add_url_rule("/equipe", "pagina_equipe", lambda: pagina("equipe.html"))

    @bp.route("/casa-web/<nome>")
    def arquivo(nome):
        if nome not in ("mesa.js", "equipe.js", "comum.js", "casa.css"):
            return nao("não existe", 404)
        return send_from_directory(WEB, nome)

    # ── cliente ─────────────────────────────────────────────────────────────
    def cliente():
        e = entrar("X-Casa-Mesa")
        if not e or e[1]["papel"] != "mesa":
            return None, nao("muitas tentativas", 429) if erradas.passou(ip()) else nao("este QR não vale mais: peça ajuda à equipe", 404)
        v = request.headers.get("X-Casa-Visita", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", v):
            return None, nao("aparelho não identificado")
        if por_aparelho.passou(v) or leituras.passou(e[2] + e[1]["nome"]):
            return None, nao("muitos toques: espere um pouco", 429)
        return (e[0], e[1]["nome"], v, e[2]), None

    @bp.route("/api/casa/cliente/cardapio")
    def cardapio():
        x, erro = cliente()
        if erro:
            return erro
        n = x[0].negocio()
        return jsonify({"ok": True, "casa": n["nome"], "moeda": n["moeda"], "aberta": n["aberta"] == "sim", "mesa": x[1], "itens": x[0].cardapio(),
                        "imposto": (x[0].imposto() or {}).get("modo", "")})

    @bp.route("/api/casa/cliente/pedidos")
    def pedidos():
        x, erro = cliente()
        return erro or jsonify({"ok": True, "pedidos": x[0].da_visita(x[2]), "conta": x[0].conta_da_visita(x[2])})

    @bp.route("/api/casa/cliente/pedir", methods=["POST"])
    def pedir():
        x, erro = cliente()
        if erro:
            return erro
        if por_mesa.passou(x[3] + x[1]):
            return nao("muitos pedidos seguidos nesta mesa", 429)
        if x[0].negocio()["aberta"] != "sim":
            return nao("a casa está fechada")
        d = corpo()
        if not isinstance(d.get("itens"), list) or not all(isinstance(i, dict) for i in d["itens"]):
            return nao("pedido inválido")
        return jsonify({"ok": True, "pedido": x[0].pedir(d.get("chave"), "mesa", d["itens"], mesa=x[1], visita=x[2])})

    @bp.route("/api/casa/cliente/desistir", methods=["POST"])
    def desistir():
        x, erro = cliente()
        return erro or jsonify({"ok": True, "pedido": x[0].desistir(corpo().get("pedido"), x[2])})

    @bp.route("/api/casa/cliente/chamar", methods=["POST"])
    def chamar():
        x, erro = cliente()
        if erro:
            return erro
        x[0].chamar(x[1], corpo().get("tipo"))
        return jsonify({"ok": True})

    # ── equipe ──────────────────────────────────────────────────────────────
    def equipe(*papeis):
        e = entrar("X-Casa-Equipe")
        if not e or e[1]["papel"] == "mesa":
            return None, nao("muitas tentativas", 429) if erradas.passou(ip()) else nao("este aparelho não tem acesso", 403)
        if papeis and e[1]["papel"] not in papeis:
            return None, nao("este aparelho não pode fazer isso", 403)
        return e, None

    @bp.route("/api/casa/equipe/painel")
    def painel():
        e, erro = equipe()
        if erro:
            return erro
        n, p = e[0].negocio(), e[0].painel()
        if e[1]["papel"] == "cozinha":                       # a cozinha não precisa ver dinheiro nem pedido ainda sem aceite
            p = {"contas": [], "chamados": [], "pedidos": [
                {**{k: q[k] for k in ("id", "senha", "canal", "mesa", "estado", "ts")},
                 "itens": [{k: i[k] for k in ("nome", "qtd", "obs")} for i in q["itens"]]} for q in p["pedidos"] if q["estado"] != "aguardando"]}
        return jsonify({"ok": True, "casa": n["nome"], "moeda": n["moeda"], "papel": e[1]["papel"], "agora": time.time(), **p})

    @bp.route("/api/casa/equipe/andar", methods=["POST"])
    def andar():
        e, erro = equipe()
        if erro:
            return erro
        d, q = corpo(), e[1]
        if not isinstance(d.get("estado"), str) or d["estado"] not in PAPEIS[q["papel"]]:
            return nao("este aparelho não pode fazer isso", 403)
        e[0].andar(d.get("pedido"), d["estado"], f"{q['papel']}: {q['nome']}", d.get("usado") is True)
        return jsonify({"ok": True})

    @bp.route("/api/casa/equipe/atender", methods=["POST"])
    def atender():
        e, erro = equipe("salao", "caixa")
        if erro:
            return erro
        e[0].atender(corpo().get("chamado"))
        return jsonify({"ok": True})

    @bp.route("/api/casa/equipe/conta", methods=["POST"])
    def conta():
        e, erro = equipe("salao", "caixa")
        d = corpo()
        return erro or jsonify({"ok": True, **e[0].fechar_conta(d.get("mesa"), d.get("total"), d.get("forma"))})

    # ── dono ────────────────────────────────────────────────────────────────
    def do_dono(i):
        quem = carteira()
        return cart.abrir(i) if quem and i in cart.do_dono(quem) else None

    @bp.route("/api/casa/dono/criar", methods=["POST"])
    def criar():
        quem, d = carteira(), corpo()
        if not quem:
            return nao("entre com a sua carteira", 403)
        if not casas_novas:
            return nao("os dados agora ficam no servidor da própria loja: atualize o app", 403)
        return jsonify({"ok": True, "casa": cart.criar(quem, nome=d.get("nome"), moeda=d.get("moeda"), idioma=d.get("idioma", "pt"))})

    @bp.route("/api/casa/dono/minhas")
    def minhas():
        quem = carteira()
        return jsonify({"ok": True, "casas": [{"id": i, **cart.abrir(i).negocio()} for i in cart.do_dono(quem)]}) if quem else nao("entre", 403)

    @bp.route("/api/casa/dono/<i>/<acao>", methods=["POST"])
    def agir(i, acao):
        c, d = do_dono(i), corpo()
        if not c:
            return nao("só o dono da casa", 403)
        if acao == "negocio":
            return jsonify({"ok": True, **c.negocio(**{k: v for k, v in d.items() if k in ("nome", "moeda", "idioma", "aberta")})})
        if acao == "imposto":                                # sem "imposto" no corpo: só lê, com o ponto de partida do país, se houver
            novo = c.imposto(d["imposto"]) if d.get("imposto") is not None else c.imposto(tirar=d.get("tirar") is True)
            return jsonify({"ok": True, "imposto": novo, "sugestao": imposto.SUGESTOES.get(str(d.get("pais") or "").upper())})
        if acao == "acesso":
            papel, chave = d.get("papel"), c.dar_acesso(d.get("papel"), d.get("nome"))
            return jsonify({"ok": True, "pagina": "mesa" if papel == "mesa" else "equipe", "chave": f"{i}.{chave}"})
        if acao == "tirar_acesso":
            return jsonify({"ok": c.tirar_acesso(d.get("papel"), d.get("nome"))})
        if acao == "ingrediente":
            return jsonify({"ok": True, "id": c.ingrediente(str(d.get("nome", "")), d.get("unidade"), d.get("minimo", 0), d.get("dias_entrega", 1))})
        if acao == "item":
            f = d.get("ficha") or {}
            if not isinstance(f, dict) or not all(str(k).isdigit() for k in f):
                return nao("ficha inválida")
            al = d.get("alergenicos")
            return jsonify({"ok": True, "id": c.item(str(d.get("nome", "")), d.get("preco"), {int(k): v for k, v in f.items()},
                                                     categoria=str(d.get("categoria", "")), descricao=str(d.get("descricao", "")),
                                                     alergenicos=al if isinstance(al, str) else None)})
        if acao == "movimento":
            c.movimentar(d.get("ingrediente"), d.get("qtd"), d.get("tipo"), "dono", d.get("custo", 0), str(d.get("motivo", "")))
            return jsonify({"ok": True, "saldo": c.saldo(d.get("ingrediente"))})
        if acao == "ver":
            return jsonify({"ok": True, **c.para_o_dono()})
        if acao == "mudar_item":
            c.mudar_item(d.get("item"), **{k: v for k, v in d.items() if k != "item"})
            return jsonify({"ok": True})
        if acao == "codigo":                                 # bipou: já conheço? senão, rascunho da internet (só o número sai daqui)
            texto = d.get("codigo")
            lido = codigos.ler(texto)
            if not lido:
                return nao("não consegui ler esse código — tente de novo")
            p = c.por_codigo(texto)
            rasc = None
            if not p and "gtin" in lido and not buscas.passou(i):
                rasc = pesquisa.procurar(lido["gtin"], str(d.get("idioma") or "pt")[:2])
            return jsonify({"ok": True, "lido": lido, "produto": p, "rascunho": rasc})
        if acao == "ligar_codigo":
            return jsonify({"ok": True, "gtin": c.ligar_codigo(d.get("codigo"), d.get("ingrediente"), d.get("fator", 1))})
        if acao == "receber":
            return jsonify({"ok": True, **c.receber(d.get("codigo"), d.get("embalagens"), d.get("custo", 0), "dono")})
        if acao == "revenda":                                # produto pronto: estoque + código + item à venda, tudo ou nada
            return jsonify({"ok": True, **c.novo_de_revenda(d)})
        if acao == "resumo":
            hoje = time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1))
            return jsonify({"ok": True, "hoje": c.resultado(hoje, time.time() + 1), "avisos": c.avisos()})
        return nao("não existe", 404)

    return bp


assert "mesa" in CANAIS
