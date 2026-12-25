# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""O coração de um estabelecimento (26/12/2026, etapa 1 de docs/plano_estabelecimentos.md).

Um banco SQLite por casa (exceção à regra "sem banco": aqui perder um pedido é perder dinheiro). Regras:
  • dinheiro em centavos inteiros; estoque em unidades inteiras (g, ml, un) — nada de número quebrado;
  • o estoque é um LIVRO: só se acrescenta movimento (o banco recusa mudar ou apagar); saldo = soma do livro;
  • vender baixa os ingredientes da ficha técnica; sem ingrediente não vende (nem em dois celulares ao mesmo tempo);
  • cada pedido traz uma chave de quem pediu: tocar duas vezes devolve o mesmo pedido;
  • preço e custo vêm da casa, nunca do celular do cliente.
Quem pode chamar cada função é decidido na porta (rotas), não aqui.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from core.estabelecimento import codigos

CANAIS = ("mesa", "garcom", "balcao", "retirada", "entrega")
UNIDADES = ("un", "g", "ml")
CAMINHO = {"aguardando": ("aceito", "cancelado"), "aceito": ("preparando", "cancelado"),
           "preparando": ("pronto", "cancelado"), "pronto": ("entregue",), "entregue": (), "cancelado": ()}
DIAS_PARA_PREVER = 14                  # menos história que isto = "ainda aprendendo", vale o mínimo do comerciante

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS ingrediente(id INTEGER PRIMARY KEY, nome TEXT NOT NULL UNIQUE, unidade TEXT NOT NULL,
  minimo INTEGER NOT NULL DEFAULT 0, dias_entrega INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS movimento(id INTEGER PRIMARY KEY, ingrediente INTEGER NOT NULL REFERENCES ingrediente(id),
  qtd INTEGER NOT NULL, tipo TEXT NOT NULL CHECK(tipo IN ('compra','venda','estorno','perda','ajuste','enviado','recebido')),
  custo INTEGER NOT NULL DEFAULT 0, pedido TEXT, quem TEXT NOT NULL, motivo TEXT NOT NULL DEFAULT '', ts REAL NOT NULL);
CREATE INDEX IF NOT EXISTS mov_ing ON movimento(ingrediente, ts);
CREATE TRIGGER IF NOT EXISTS mov_fixo BEFORE UPDATE ON movimento BEGIN SELECT RAISE(ABORT,'o livro nao muda'); END;
CREATE TRIGGER IF NOT EXISTS mov_fica BEFORE DELETE ON movimento BEGIN SELECT RAISE(ABORT,'o livro nao apaga'); END;
CREATE TABLE IF NOT EXISTS item(id INTEGER PRIMARY KEY, nome TEXT NOT NULL, preco INTEGER NOT NULL CHECK(preco>=0),
  setor TEXT NOT NULL DEFAULT 'cozinha', ativo INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS ficha(item INTEGER NOT NULL REFERENCES item(id), ingrediente INTEGER NOT NULL REFERENCES ingrediente(id),
  qtd INTEGER NOT NULL CHECK(qtd>0), PRIMARY KEY(item, ingrediente));
CREATE TABLE IF NOT EXISTS pedido(id INTEGER PRIMARY KEY, chave TEXT NOT NULL UNIQUE, dia TEXT NOT NULL, senha INTEGER NOT NULL,
  canal TEXT NOT NULL, mesa TEXT NOT NULL DEFAULT '', total INTEGER NOT NULL, custo INTEGER NOT NULL, sem_ficha INTEGER NOT NULL,
  estado TEXT NOT NULL, ts REAL NOT NULL, UNIQUE(dia, senha));
CREATE TABLE IF NOT EXISTS linha(pedido INTEGER NOT NULL REFERENCES pedido(id), item INTEGER NOT NULL, nome TEXT NOT NULL,
  preco INTEGER NOT NULL, qtd INTEGER NOT NULL, obs TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS codigo(gtin TEXT PRIMARY KEY, ingrediente INTEGER NOT NULL REFERENCES ingrediente(id),
  fator INTEGER NOT NULL CHECK(fator>0));
CREATE TABLE IF NOT EXISTS envio(id TEXT PRIMARY KEY, destino TEXT NOT NULL, gtin TEXT NOT NULL, embalagens INTEGER NOT NULL,
  custo INTEGER NOT NULL, quem TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS chegada(id TEXT PRIMARY KEY, origem TEXT NOT NULL, embalagens INTEGER NOT NULL, falta INTEGER NOT NULL,
  motivo TEXT NOT NULL, quem TEXT NOT NULL, ts REAL NOT NULL);
"""


class Recusado(ValueError):
    """Pedido que a casa não aceita, com o motivo em linguagem de gente."""


def _inteiro(v, nome: str, minimo: int, maximo: int) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not minimo <= v <= maximo:
        raise Recusado(f"{nome} inválido")
    return v


class Casa:
    def __init__(self, arquivo: str | Path):
        self.arquivo = str(arquivo)
        Path(arquivo).parent.mkdir(parents=True, exist_ok=True)
        c = self._abrir()
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(_ESQUEMA)
        finally:
            c.close()

    def _abrir(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.arquivo, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA synchronous=FULL")            # queda de luz não leva pedido confirmado
        return c

    @contextmanager
    def _mexer(self):
        """Tudo ou nada, um de cada vez."""
        c = self._abrir()
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.execute("COMMIT")
        except BaseException:
            if c.in_transaction:
                c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    def _ler(self, sql: str, *a) -> list[dict]:
        c = self._abrir()
        try:
            return [dict(r) for r in c.execute(sql, a)]
        finally:
            c.close()

    # ── cadastro ────────────────────────────────────────────────────────────
    def ingrediente(self, nome: str, unidade: str, minimo: int = 0, dias_entrega: int = 1) -> int:
        if unidade not in UNIDADES or not nome.strip():
            raise Recusado("ingrediente inválido")
        _inteiro(minimo, "mínimo", 0, 10**9)
        _inteiro(dias_entrega, "prazo do fornecedor", 0, 90)
        with self._mexer() as c:
            return c.execute("INSERT INTO ingrediente(nome,unidade,minimo,dias_entrega) VALUES(?,?,?,?)",
                             (nome.strip()[:80], unidade, minimo, dias_entrega)).lastrowid

    def item(self, nome: str, preco: int, ficha: dict[int, int] | None = None, setor: str = "cozinha") -> int:
        if not nome.strip():
            raise Recusado("item sem nome")
        _inteiro(preco, "preço", 0, 10**9)
        with self._mexer() as c:
            i = c.execute("INSERT INTO item(nome,preco,setor) VALUES(?,?,?)", (nome.strip()[:80], preco, setor[:30])).lastrowid
            for ing, q in (ficha or {}).items():
                c.execute("INSERT INTO ficha VALUES(?,?,?)", (i, ing, _inteiro(q, "quantidade", 1, 10**7)))
            return i

    # ── estoque ─────────────────────────────────────────────────────────────
    def movimentar(self, ingrediente: int, qtd: int, tipo: str, quem: str, custo: int = 0, motivo: str = "",
                   ts: float | None = None) -> None:
        """Compra (+), perda (−) ou ajuste de contagem (±, com motivo). Venda e estorno só nascem de pedido."""
        if tipo not in ("compra", "perda", "ajuste") or not quem:
            raise Recusado("movimento inválido")
        _inteiro(qtd, "quantidade", -10**9, 10**9)
        _inteiro(custo, "custo", 0, 10**11)
        if qtd == 0 or (tipo == "compra" and qtd < 0) or (tipo == "perda" and qtd > 0) or (custo and tipo != "compra"):
            raise Recusado("quantidade ou custo não combina com o tipo")
        if tipo == "ajuste" and not motivo.strip():
            raise Recusado("ajuste precisa de motivo")
        with self._mexer() as c:
            if qtd < 0 and self._saldo(c, ingrediente) + qtd < 0:
                raise Recusado("não há tudo isso no estoque")
            c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,custo,quem,motivo,ts) VALUES(?,?,?,?,?,?,?)",
                      (ingrediente, qtd, tipo, custo, quem, motivo.strip()[:200], ts or time.time()))

    @staticmethod
    def _saldo(c, ing: int) -> int:
        return c.execute("SELECT COALESCE(SUM(qtd),0) FROM movimento WHERE ingrediente=?", (ing,)).fetchone()[0]

    @staticmethod
    def _custo(c, ing: int, qtd: int) -> int:
        """Custo médio das compras, em centavos, para qtd unidades."""
        q, v = c.execute("SELECT COALESCE(SUM(qtd),0), COALESCE(SUM(custo),0) FROM movimento WHERE ingrediente=? AND tipo IN ('compra','recebido')",
                         (ing,)).fetchone()
        return (v * qtd + q // 2) // q if q else 0

    def saldo(self, ing: int) -> int:
        return self._ler("SELECT COALESCE(SUM(qtd),0) s FROM movimento WHERE ingrediente=?", ing)[0]["s"]

    # ── código de barras ────────────────────────────────────────────────────
    def ligar_codigo(self, texto: str, ingrediente: int, fator: int = 1) -> str:
        """fator = quanto entra no estoque a cada leitura (garrafa 1, caixa 12, saco de 5 kg = 5000 g)."""
        lido = codigos.ler(texto) or {}
        if "gtin" not in lido:
            raise Recusado("não consegui ler esse código — tente de novo")
        _inteiro(fator, "quantidade por embalagem", 1, 10**7)
        with self._mexer() as c:
            ja = c.execute("SELECT ingrediente,fator FROM codigo WHERE gtin=?", (lido["gtin"],)).fetchone()
            if ja and tuple(ja) != (ingrediente, fator):
                raise Recusado("esse código já é de outro produto ou tem outra quantidade")
            c.execute("INSERT OR IGNORE INTO codigo VALUES(?,?,?)", (lido["gtin"], ingrediente, fator))
        return lido["gtin"]

    def por_codigo(self, texto: str) -> dict | None:
        """{"ingrediente","nome","fator","itens":[à venda que usam só ele]} ou None: produto ainda não cadastrado."""
        g = (codigos.ler(texto) or {}).get("gtin")
        r = self._ler("SELECT i.id ingrediente, i.nome, i.unidade, k.fator FROM codigo k JOIN ingrediente i ON i.id=k.ingrediente "
                      "WHERE k.gtin=?", g) if g else []
        if not r:
            return None
        r[0]["itens"] = self._ler("SELECT id,nome,preco FROM item WHERE ativo=1 AND id IN (SELECT item FROM ficha WHERE ingrediente=?) "
                                  "AND (SELECT COUNT(*) FROM ficha f WHERE f.item=item.id)=1", r[0]["ingrediente"])
        return r[0]

    def receber(self, texto: str, embalagens: int, custo: int, quem: str) -> dict:
        """Mercadoria chegando: lê o código e dá entrada no livro."""
        p = self.por_codigo(texto)
        if not p:
            raise Recusado("produto novo: cadastre antes de dar entrada")
        qtd = _inteiro(embalagens, "quantidade", 1, 10**5) * p["fator"]
        self.movimentar(p["ingrediente"], qtd, "compra", quem, custo=custo)
        return {**p, "entrou": qtd, "saldo": self.saldo(p["ingrediente"])}

    # ── pedidos ─────────────────────────────────────────────────────────────
    def pedir(self, chave: str, canal: str, itens: list[dict], mesa: str = "", confirmado: bool = False,
              ts: float | None = None) -> dict:
        """itens = [{"item": id, "qtd": n, "obs": "sem cebola"}]. confirmado=True quando é a equipe que registra; pedido vindo do
        celular do cliente fica "aguardando" o toque de alguém da casa. A mesma chave devolve o mesmo pedido."""
        if canal not in CANAIS or not isinstance(chave, str) or not 8 <= len(chave) <= 80:
            raise Recusado("pedido inválido")
        if not isinstance(itens, list) or not 1 <= len(itens) <= 60:
            raise Recusado("o pedido precisa ter de 1 a 60 itens")
        ts = ts or time.time()
        with self._mexer() as c:
            ja = c.execute("SELECT id FROM pedido WHERE chave=?", (chave,)).fetchone()
            if ja:
                return self._pedido(c, ja["id"])
            linhas, gasto, total, sem_ficha = [], {}, 0, 0
            for x in itens:
                q = _inteiro(x.get("qtd", 1), "quantidade", 1, 99)
                it = c.execute("SELECT * FROM item WHERE id=? AND ativo=1", (x.get("item"),)).fetchone()
                if not it:
                    raise Recusado("um dos itens não está mais no cardápio")
                linhas.append((it["id"], it["nome"], it["preco"], q, str(x.get("obs") or "")[:200]))
                total += it["preco"] * q
                fic = c.execute("SELECT ingrediente,qtd FROM ficha WHERE item=?", (it["id"],)).fetchall()
                sem_ficha += not fic
                for f in fic:
                    gasto[f["ingrediente"]] = gasto.get(f["ingrediente"], 0) + f["qtd"] * q
            custo = 0
            for ing, q in gasto.items():
                if self._saldo(c, ing) < q:
                    nome = c.execute("SELECT nome FROM ingrediente WHERE id=?", (ing,)).fetchone()[0]
                    raise Recusado(f"acabou: {nome}")
                custo += self._custo(c, ing, q)
            dia = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            senha = c.execute("SELECT COALESCE(MAX(senha),0)+1 FROM pedido WHERE dia=?", (dia,)).fetchone()[0]
            pid = c.execute("INSERT INTO pedido(chave,dia,senha,canal,mesa,total,custo,sem_ficha,estado,ts) VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (chave, dia, senha, canal, str(mesa)[:20], total, custo, sem_ficha,
                             "aceito" if confirmado else "aguardando", ts)).lastrowid
            c.executemany("INSERT INTO linha VALUES(?,?,?,?,?,?)", [(pid, *x) for x in linhas])
            c.executemany("INSERT INTO movimento(ingrediente,qtd,tipo,pedido,quem,ts) VALUES(?,?,'venda',?,'pedido',?)",
                          [(ing, -q, str(pid), ts) for ing, q in gasto.items()])
            return self._pedido(c, pid)

    @staticmethod
    def _pedido(c, pid: int) -> dict:
        """O que o cliente pode ver: sem custo."""
        p = dict(c.execute("SELECT id,senha,canal,mesa,total,estado,ts FROM pedido WHERE id=?", (pid,)).fetchone())
        p["itens"] = [dict(r) for r in c.execute("SELECT item,nome,preco,qtd,obs FROM linha WHERE pedido=?", (pid,))]
        return p

    def andar(self, pid: int, estado: str, quem: str, usado: bool = False) -> dict:
        """Muda a situação só pelo caminho permitido. Cancelar devolve os ingredientes, menos se a comida já foi feita (usado=True)."""
        with self._mexer() as c:
            p = c.execute("SELECT estado FROM pedido WHERE id=?", (pid,)).fetchone()
            if not p:
                raise Recusado("pedido não encontrado")
            if estado not in CAMINHO[p["estado"]]:
                raise Recusado(f"de \"{p['estado']}\" não dá para ir a \"{estado}\"")
            c.execute("UPDATE pedido SET estado=? WHERE id=?", (estado, pid))
            if estado == "cancelado":
                agora = time.time()
                for m in c.execute("SELECT ingrediente,qtd FROM movimento WHERE pedido=? AND tipo='venda'", (str(pid),)).fetchall():
                    c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,pedido,quem,ts) VALUES(?,?,'estorno',?,?,?)",
                              (m["ingrediente"], -m["qtd"], str(pid), quem, agora))
                    if usado:
                        c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,pedido,quem,motivo,ts) VALUES(?,?,'perda',?,?,?,?)",
                                  (m["ingrediente"], m["qtd"], str(pid), quem, "pedido cancelado depois de feito", agora))
            return self._pedido(c, pid)

    # ── o que o comerciante quer saber ──────────────────────────────────────
    def resultado(self, inicio: float, fim: float) -> dict:
        """Vendas, custo do que foi usado, perdas e margem do período. Diz quantos pedidos têm item sem ficha técnica."""
        c = self._abrir()
        try:
            v = c.execute("SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(custo),0) k, COALESCE(SUM(sem_ficha>0),0) s "
                          "FROM pedido WHERE estado='entregue' AND ts>=? AND ts<?", (inicio, fim)).fetchone()
            perdas = sum(self._custo(c, r["ingrediente"], -r["q"]) for r in c.execute(
                "SELECT ingrediente, SUM(qtd) q FROM movimento WHERE tipo='perda' AND ts>=? AND ts<? GROUP BY ingrediente",
                (inicio, fim)).fetchall())
            return {"pedidos": v["n"], "vendas": v["t"], "custo": v["k"], "perdas": perdas,
                    "margem": v["t"] - v["k"] - perdas, "pedidos_sem_custo_completo": v["s"]}
        finally:
            c.close()

    def avisos(self, agora: float | None = None, janela: int = 28) -> list[dict]:
        """O que comprar antes de acabar. Previsão = gasto médio de cada dia da semana; com pouca história, usa só o mínimo."""
        agora = agora or time.time()
        r = []
        for i in self._ler("SELECT * FROM ingrediente"):
            s = self.saldo(i["id"])
            movs = self._ler("SELECT qtd, ts FROM movimento WHERE ingrediente=? AND tipo IN ('venda','estorno') AND ts>=? AND ts<?",
                             i["id"], agora - janela * 86400, agora)
            hist = (agora - min((m["ts"] for m in movs), default=agora)) / 86400
            dias = None
            if hist >= DIAS_PARA_PREVER:
                gasto, vezes = [0] * 7, [0] * 7
                for m in movs:
                    gasto[datetime.fromtimestamp(m["ts"]).weekday()] -= m["qtd"]
                for d in range(int(hist)):
                    vezes[datetime.fromtimestamp(agora - (d + 1) * 86400).weekday()] += 1
                resta, dias = s, 0
                while resta > 0 and dias < 60:
                    w = datetime.fromtimestamp(agora + dias * 86400).weekday()
                    resta -= gasto[w] / max(vezes[w], 1)
                    dias += 1
                if resta <= 0:
                    dias = max(dias - 1, 0)              # dias inteiros garantidos
            comprar = s <= i["minimo"] or (dias is not None and dias <= i["dias_entrega"] + 1)
            if comprar:
                r.append({"ingrediente": i["id"], "nome": i["nome"], "saldo": s, "unidade": i["unidade"], "dias": dias,
                          "aprendendo": dias is None})
        return r
