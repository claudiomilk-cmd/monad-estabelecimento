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

from core.estabelecimento import codigos, conselho, imposto, pesquisa
from core.estabelecimento.casa import CANAIS, PAPEIS, Casa, Recusado
from core.estabelecimento.entrega import Ponte
from core.estabelecimento.estacoes import Estacoes
from core.estabelecimento.frases import dizer

WEB = Path(__file__).with_name("web")
_ID = re.compile(r"[a-z0-9]{12}")
_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'")


MUDAM = {"ingrediente", "item", "movimento", "mudar_item", "ligar_codigo", "receber", "revenda", "vender", "andar", "conta", "pagar"}
ANOTA = ("item", "nome", "preco", "ingrediente", "qtd", "tipo", "motivo", "codigo", "embalagens", "quantidade", "custo", "canal", "mesa", "pedido", "estado",
         "usado", "total", "gorjeta", "forma", "ativo", "imposto", "onde", "mnda")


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

    def todas(self) -> list[str]:
        with self._indice() as c:
            return [r[0] for r in c.execute("SELECT id FROM casa ORDER BY ts")]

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
    por_aparelho, leituras, por_mesa, erradas, buscas, por_estacao = Freio(60), Freio(900), Freio(30), Freio(30), Freio(15), Freio(300)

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
        if nome not in ("mesa.js", "equipe.js", "comum.js", "casa.css", "icone.png"):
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
        return jsonify({"ok": True, "casa": n["nome"], "moeda": n["moeda"], "aberta": n["aberta"] == "sim", "mesa": x[1], "itens": [{k: v for k, v in i.items() if k != "mnda"} for i in x[0].cardapio()],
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
        n, p = e[0].negocio(), painel_de(e[0], e[1]["papel"] == "cozinha")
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

    # ── o que dono e estações fazem igual ───────────────────────────────────
    est: dict[str, Estacoes] = {}
    m_est = threading.Lock()

    def estacoes(i: str, c: Casa) -> Estacoes:
        with m_est:
            if i not in est:
                est[i] = Estacoes(c, i)
            return est[i]

    def painel_de(c: Casa, so_cozinha: bool) -> dict:
        p = c.painel()
        if so_cozinha:                                       # a cozinha não precisa ver dinheiro nem pedido ainda sem aceite
            p = {"contas": [], "chamados": [], "balcao": [], "pedidos": [
                {**{k: q[k] for k in ("id", "senha", "canal", "mesa", "estado", "ts")},
                 "itens": [{k: x[k] for k in ("nome", "qtd", "obs")} for x in q["itens"]]} for q in p["pedidos"] if q["estado"] != "aguardando"]}
        return p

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
        if acao == "ver":
            return jsonify({"ok": True, **c.para_o_dono()})
        if acao == "estacoes":
            return jsonify({"ok": True, **estacoes(i, c).lista()})
        if acao == "funcao":
            return jsonify({"ok": True, **estacoes(i, c).funcao(d.get("nome"), d.get("pode"))})
        if acao == "convidar":
            return jsonify({"ok": True, "convite": f"{i}.{estacoes(i, c).convidar(d.get('nome'), d.get('funcao'))}"})
        if acao == "revogar":
            return jsonify({"ok": estacoes(i, c).revogar(d.get("estacao"))})
        if acao == "recibo_da_casa":
            return jsonify({"ok": True, **c.recibo_da_casa(d)})
        if acao == "conversa":                               # sem "respostas": só lê
            r = conselho.respostas(c, d["respostas"] if isinstance(d.get("respostas"), dict) else None)
            return jsonify({"ok": True, "perguntas": [{"id": p, "opcoes": o, "varias": v} for p, o, v in conselho.PERGUNTAS], "respostas": r,
                            "sugestoes": conselho.sugestoes(c, r, len(estacoes(i, c).lista()["funcoes"]), Ponte(c, i).situacao()["ligada"])})
        if acao == "ponte" and not casas_novas:               # casa antiga guardada na rede: a ponte é do servidor da própria loja
            return nao("não existe", 404)
        if acao == "ponte":
            p, q = Ponte(c, i), d.get("fazer")
            r = p.preparar(d.get("carteira")) if q == "preparar" else p.ligar(d.get("nome")) if q == "ligar" else p.desligar() if q == "desligar" else p.situacao()
            if q in ("ligar", "desligar"):
                estacoes(i, c).anotar("dono", "ponte", q)
            return jsonify({"ok": True, **r})
        if acao == "diario":
            return jsonify({"ok": True, **estacoes(i, c).diario()})
        return executar(i, c, d, acao, "dono")

    def executar(i: str, c: Casa, d: dict, acao: str, quem: str):
        """Faz e, se mudou alguma coisa, deixa no diário."""
        r = fazer(i, c, d, acao, quem)
        if acao in MUDAM and not isinstance(r, tuple):       # recusa vem como (resposta, código)
            estacoes(i, c).anotar(quem, acao, " ".join(f"{k}={d[k]}" for k in ANOTA if d.get(k) not in (None, "")))
        return r

    def fazer(i: str, c: Casa, d: dict, acao: str, quem: str):
        tipo = d.get("imposto") if acao in ("item", "revenda") else None
        if tipo and (not isinstance(tipo, str) or tipo not in {x["id"] for x in (c.imposto() or {"classes": []})["classes"]}):
            return nao("imposto inválido")

        extra = {k: d[k] for k in ("onde", "mnda") if k in d} if acao in ("item", "revenda") else {}
        c.conferir_muda(extra)
        if tipo:
            extra["imposto"] = tipo

        def com_tipo(item: int) -> int:                      # conferido antes de criar; aqui só marca
            if extra:
                c.mudar_item(item, **extra)
            return item
        if acao == "ingrediente":
            return jsonify({"ok": True, "id": c.ingrediente(str(d.get("nome", "")), d.get("unidade"), d.get("minimo", 0), d.get("dias_entrega", 1))})
        if acao == "item":
            f = d.get("ficha") or {}
            if not isinstance(f, dict) or not all(str(k).isdigit() for k in f):
                return nao("ficha inválida")
            al = d.get("alergenicos")
            return jsonify({"ok": True, "id": com_tipo(c.item(str(d.get("nome", "")), d.get("preco"), {int(k): v for k, v in f.items()},
                                                              categoria=str(d.get("categoria", "")), descricao=str(d.get("descricao", "")),
                                                              alergenicos=al if isinstance(al, str) else None))})
        if acao == "movimento":
            c.movimentar(d.get("ingrediente"), d.get("qtd"), d.get("tipo"), quem, d.get("custo", 0), str(d.get("motivo", "")))
            return jsonify({"ok": True, "saldo": c.saldo(d.get("ingrediente"))})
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
            return jsonify({"ok": True, **c.receber(d.get("codigo"), d.get("embalagens"), d.get("custo", 0), quem)})
        if acao == "revenda":                                # produto pronto: estoque + código + item à venda, tudo ou nada
            r = c.novo_de_revenda(d, quem)
            com_tipo(r["item"])
            return jsonify({"ok": True, **r})
        if acao == "resumo":
            hoje = time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1))
            return jsonify({"ok": True, "hoje": c.resultado(hoje, time.time() + 1), "avisos": c.avisos()})
        if acao == "recibo":
            return jsonify({"ok": True, **c.recibo(d.get("numero"))})
        if acao == "analise":
            return jsonify({"ok": True, **conselho.analisar(c)})
        if acao == "vender":                                 # balcão, garçom, telefone: quem registra é a casa, já nasce aceito
            canal, mesa, itens = d.get("canal"), d.get("mesa") or "", d.get("itens")
            if not isinstance(itens, list) or not all(isinstance(x, dict) for x in itens) or canal not in ("garcom", "balcao", "retirada", "entrega") \
                    or not isinstance(mesa, str) or (canal == "garcom") != bool(mesa):
                return nao("pedido inválido")
            if mesa and not c.tem_mesa(mesa):
                return nao("mesa não encontrada")
            p = c.pedir(d.get("chave"), canal, itens, mesa=mesa, confirmado=True)
            return jsonify({"ok": True, "pedido": p, "conta": c.conta_do_pedido(p["id"])})
        if acao == "painel":
            return jsonify({"ok": True, "agora": time.time(), **painel_de(c, False)})
        if acao == "andar":
            if not isinstance(d.get("estado"), str):
                return nao("pedido inválido")
            c.andar(d.get("pedido"), d["estado"], quem, d.get("usado") is True)
            return jsonify({"ok": True})
        if acao == "atender":
            c.atender(d.get("chamado"))
            return jsonify({"ok": True})
        if acao == "conta":
            return jsonify({"ok": True, **c.fechar_conta(d.get("mesa"), d.get("total"), d.get("forma"), d.get("gorjeta", 0))})
        if acao == "pagar":
            return jsonify({"ok": True, **c.pagar_pedido(d.get("pedido"), d.get("total"), d.get("forma"), d.get("gorjeta", 0))})
        return nao("não existe", 404)

    # ── estações ────────────────────────────────────────────────────────────
    def permitido(acao: str, d: dict, pode: set) -> bool:
        """Lista fechada: ação que não está aqui é negada."""
        if acao == "andar":
            return "pedidos" in pode or ("preparar" in pode and d.get("estado") in ("preparando", "pronto"))
        if acao == "movimento":
            return ("entrada" if d.get("tipo") == "compra" else "perdas") in pode
        if acao == "mudar_item":
            return ("precos" if {"preco", "imposto", "mnda"} & d.keys() else "produtos") in pode and \
                   ("produtos" in pode or not d.keys() - {"item", "preco", "imposto", "mnda"})
        return bool({"painel": {"pedidos", "preparar", "contas"}, "vender": {"vender"}, "atender": {"pedidos"}, "conta": {"contas"}, "pagar": {"contas"},
                     "ingrediente": {"produtos"}, "item": {"produtos"}, "revenda": {"produtos"}, "codigo": {"entrada", "produtos", "estoque_ver", "vender"},
                     "ligar_codigo": {"produtos"}, "receber": {"entrada"}, "resumo": {"resultado"}, "analise": {"resultado"}, "recibo": {"contas"}}.get(acao, set()) & pode)

    def o_que_ve(c: Casa, pode: set) -> dict:
        t = c.para_o_dono()
        r: dict = {"imposto": t["imposto"], "lugares": t["lugares"]}
        if pode & {"vender", "produtos", "precos"}:
            campos = ("id", "nome", "preco", "categoria", "descricao", "alergenicos", "ativo", "imposto", "onde", "mnda") + (("ficha",) if "produtos" in pode else ())
            r["itens"] = [{k: x[k] for k in campos} for x in t["itens"]]
        if pode & {"estoque_ver", "entrada", "produtos", "perdas"}:
            r["estoque"] = [{k: x[k] for k in ("id", "nome", "unidade", "minimo", "saldo")} for x in t["estoque"]]
        if "estoque_ver" in pode:
            r["avisos"] = t["avisos"]
        if "contas" in pode:
            r["recibo"] = t["recibo"]
        if "vender" in pode:
            r["mesas"] = [a["nome"] for a in t["acessos"] if a["papel"] == "mesa"]
        return r

    @bp.route("/api/casa/estacao/<i>/<acao>", methods=["POST"])
    def da_estacao(i, acao):
        c, d = cart.abrir(i), corpo()
        if c and acao == "entrar":
            if erradas.passou(ip()):
                return nao("muitas tentativas", 429)
            r, n = estacoes(i, c).entrar(d.get("convite"), d.get("pub"), d.get("prova"), d.get("assinatura")), c.negocio()
            return jsonify({"ok": True, **r, "casa": n["nome"], "moeda": n["moeda"]})
        e, relogio = estacoes(i, c).quem(request.headers.get("X-Casa-Estacao", ""), request.method, request.full_path.rstrip("?"),
                                         request.get_data()) if c else (None, False)
        if not e:
            if not relogio and erradas.passou(ip()):
                return nao("muitas tentativas", 429)
            r, _ = nao("este aparelho não tem acesso")
            return jsonify({**r.get_json(), "agora": int(time.time()), "relogio": relogio}), 401
        if por_estacao.passou(e["id"]):
            return nao("muitos toques: espere um pouco", 429)
        if acao == "ver":
            n = c.negocio()
            return jsonify({"ok": True, "casa": n["nome"], "moeda": n["moeda"], "aberta": n["aberta"], "nome": e["nome"], "funcao": e["funcao"],
                            "pode": sorted(e["pode"]), **o_que_ve(c, e["pode"])})
        if not permitido(acao, d, e["pode"]):
            return nao("este aparelho não pode fazer isso", 403)
        if acao == "painel":
            p = painel_de(c, not e["pode"] & {"pedidos", "contas"})
            return jsonify({"ok": True, "agora": time.time(), **(p if "contas" in e["pode"] else {**p, "contas": [], "balcao": []})})
        return executar(i, c, d, acao, e["nome"])

    return bp


assert "mesa" in CANAIS
