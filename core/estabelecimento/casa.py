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

import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from core.estabelecimento import codigos, imposto

CANAIS = ("mesa", "garcom", "balcao", "retirada", "entrega")
LUGARES = ("salao", "levar", "entrega")   # o lojista diz, item por item, onde ele é vendido
LUGAR = {"mesa": "salao", "garcom": "salao", "balcao": "salao", "retirada": "levar", "entrega": "entrega"}
UNIDADES = ("un", "g", "ml")
CAMINHO = {"aguardando": ("aceito", "cancelado"), "aceito": ("preparando", "cancelado"),
           "preparando": ("pronto", "cancelado"), "pronto": ("entregue",), "entregue": (), "cancelado": ()}
PAPEIS = {"mesa": (), "cozinha": ("preparando", "pronto"), "salao": tuple(CAMINHO), "caixa": tuple(CAMINHO)}
FORMAS = ("dinheiro", "cartao", "outro")
ESPERA_ACEITE = 20 * 60                # pedido do cliente que ninguém aceitou: devolve o estoque
ESPERANDO_POR_MESA = 5                 # pedidos sem aceite ao mesmo tempo, para uma foto do QR não travar a casa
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
  setor TEXT NOT NULL DEFAULT 'cozinha', ativo INTEGER NOT NULL DEFAULT 1, categoria TEXT NOT NULL DEFAULT '',
  descricao TEXT NOT NULL DEFAULT '', alergenicos TEXT);
CREATE TABLE IF NOT EXISTS negocio(chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS acesso(hash TEXT PRIMARY KEY, papel TEXT NOT NULL, nome TEXT NOT NULL, criado REAL NOT NULL, revogado REAL);
CREATE TABLE IF NOT EXISTS chamado(id INTEGER PRIMARY KEY, mesa TEXT NOT NULL, tipo TEXT NOT NULL, ts REAL NOT NULL, atendido REAL);
CREATE TABLE IF NOT EXISTS ficha(item INTEGER NOT NULL REFERENCES item(id), ingrediente INTEGER NOT NULL REFERENCES ingrediente(id),
  qtd INTEGER NOT NULL CHECK(qtd>0), PRIMARY KEY(item, ingrediente));
CREATE TABLE IF NOT EXISTS pedido(id INTEGER PRIMARY KEY, chave TEXT NOT NULL UNIQUE, dia TEXT NOT NULL, senha INTEGER NOT NULL,
  canal TEXT NOT NULL, mesa TEXT NOT NULL DEFAULT '', total INTEGER NOT NULL, custo INTEGER NOT NULL, sem_ficha INTEGER NOT NULL,
  estado TEXT NOT NULL, ts REAL NOT NULL, visita TEXT NOT NULL DEFAULT '', pago REAL, forma TEXT, UNIQUE(dia, senha));
CREATE TABLE IF NOT EXISTS linha(pedido INTEGER NOT NULL REFERENCES pedido(id), item INTEGER NOT NULL, nome TEXT NOT NULL,
  preco INTEGER NOT NULL, qtd INTEGER NOT NULL, obs TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS codigo(gtin TEXT PRIMARY KEY, ingrediente INTEGER NOT NULL REFERENCES ingrediente(id),
  fator INTEGER NOT NULL CHECK(fator>0));
CREATE TABLE IF NOT EXISTS envio(id TEXT PRIMARY KEY, destino TEXT NOT NULL, gtin TEXT NOT NULL, embalagens INTEGER NOT NULL,
  custo INTEGER NOT NULL, quem TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS chegada(id TEXT PRIMARY KEY, origem TEXT NOT NULL, embalagens INTEGER NOT NULL, falta INTEGER NOT NULL,
  motivo TEXT NOT NULL, quem TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS conta(id INTEGER PRIMARY KEY, mesa TEXT NOT NULL, total INTEGER NOT NULL, partes TEXT NOT NULL,
  forma TEXT NOT NULL, ts REAL NOT NULL);
"""
# colunas que nasceram depois: casa antiga ganha ao abrir, sem perder nada
_COLUNAS = (("item", "imposto", "TEXT NOT NULL DEFAULT ''"), ("item", "onde", "TEXT NOT NULL DEFAULT 'salao,levar,entrega'"),
            ("item", "mnda", "INTEGER NOT NULL DEFAULT 0"), ("item", "criado", "REAL NOT NULL DEFAULT 0"), ("pedido", "rede", "TEXT NOT NULL DEFAULT ''"),
            ("conta", "gorjeta", "INTEGER NOT NULL DEFAULT 0"), ("conta", "pedidos", "TEXT NOT NULL DEFAULT '[]'"), ("linha", "taxa", "INTEGER"),
            ("pedido", "imp_modo", "TEXT NOT NULL DEFAULT ''"), ("pedido", "imp_como", "TEXT NOT NULL DEFAULT 'meio'"))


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
            c.execute("BEGIN IMMEDIATE")                       # dois processos abrindo juntos: um espera o outro
            for tab, col, tipo in _COLUNAS:
                if col not in {r["name"] for r in c.execute(f"PRAGMA table_info({tab})")}:
                    c.execute(f"ALTER TABLE {tab} ADD COLUMN {col} {tipo}")
            c.execute("COMMIT")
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

    def item(self, nome: str, preco: int, ficha: dict[int, int] | None = None, setor: str = "cozinha",
             categoria: str = "", descricao: str = "", alergenicos: str | None = None) -> int:
        """alergenicos: None = ninguém informou (o cliente é avisado); "" = a casa conferiu e não há."""
        if not nome.strip():
            raise Recusado("item sem nome")
        _inteiro(preco, "preço", 0, 10**9)
        with self._mexer() as c:
            i = c.execute("INSERT INTO item(nome,preco,setor,categoria,descricao,alergenicos,criado) VALUES(?,?,?,?,?,?,?)",
                          (nome.strip()[:80], preco, setor[:30], categoria.strip()[:40], descricao.strip()[:300],
                           None if alergenicos is None else alergenicos.strip()[:200], time.time())).lastrowid
            for ing, q in (ficha or {}).items():
                c.execute("INSERT INTO ficha VALUES(?,?,?)", (i, ing, _inteiro(q, "quantidade", 1, 10**7)))
            return i

    def conferir_muda(self, muda: dict) -> dict:
        """As colunas a mudar, já conferidas. mnda = preço na entrega pela rede, em décimos de milésimo de MNDA; 0 = não aparece lá."""
        lim = {"nome": 80, "categoria": 40, "descricao": 300, "alergenicos": 200}
        novo = {}
        for k, v in muda.items():
            if k == "preco":
                novo[k] = _inteiro(v, "preço", 0, 10**9)
            elif k == "mnda":
                novo[k] = _inteiro(v, "preço", 0, 10**11)
            elif k == "ativo" and isinstance(v, bool):
                novo[k] = int(v)
            elif k == "onde" and isinstance(v, list) and v and all(isinstance(x, str) and x in LUGARES for x in v):
                novo[k] = ",".join(x for x in LUGARES if x in v)
            elif k == "imposto" and isinstance(v, str) and (not v or v in self._classes()):
                novo[k] = v
            elif k == "alergenicos" and v is None:
                novo[k] = None
            elif k in lim and isinstance(v, str) and (v.strip() or k != "nome"):
                novo[k] = v.strip()[:lim[k]]
            else:
                raise Recusado(f"{k}: valor inválido")
        return novo

    def mudar_item(self, item: int, ficha: dict | None = None, **muda) -> None:
        """Preço, nome, textos, onde vende ou tirar/voltar ao cardápio. Pedido já feito guarda o nome e o preço da hora."""
        novo = self.conferir_muda(muda)
        if ficha is not None:
            if not isinstance(ficha, dict) or len(ficha) > 60 or not all(str(k).isdigit() for k in ficha):
                raise Recusado("receita inválida")
            ficha = {int(k): _inteiro(v, "quantidade", 1, 10**7) for k, v in ficha.items()}
        if not novo and ficha is None:
            raise Recusado("nada para mudar")
        with self._mexer() as c:                             # os nomes das colunas vêm da lista acima, nunca de quem pede
            if not c.execute("SELECT 1 FROM item WHERE id=?", (item,)).fetchone():
                raise Recusado("item não encontrado")
            if novo:
                c.execute(f"UPDATE item SET {','.join(k + '=?' for k in novo)} WHERE id=?", (*novo.values(), item))
            if ficha is not None:                            # vale para os próximos pedidos; os já feitos têm a baixa no livro
                c.execute("DELETE FROM ficha WHERE item=?", (item,))
                c.executemany("INSERT INTO ficha VALUES(?,?,?)", [(item, k, v) for k, v in ficha.items()])

    def para_o_dono(self) -> dict:
        ing = self._ler("SELECT i.*, (SELECT COALESCE(SUM(qtd),0) FROM movimento m WHERE m.ingrediente=i.id) saldo FROM ingrediente i ORDER BY nome")
        itens = self._ler("SELECT * FROM item ORDER BY ativo DESC, categoria, id")
        for i in itens:
            i["ficha"] = {str(f["ingrediente"]): f["qtd"] for f in self._ler("SELECT ingrediente,qtd FROM ficha WHERE item=?", i["id"])}
        return {"negocio": self.negocio(), "lugares": list(LUGARES), "imposto": self.imposto(), "recibo": self.recibo_da_casa(), "itens": itens, "estoque": ing,
                "acessos": self._ler("SELECT papel,nome,criado FROM acesso WHERE revogado IS NULL ORDER BY papel, LENGTH(nome), nome"),
                "avisos": self.avisos()}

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

    def novo_de_revenda(self, d: dict, quem: str = "dono") -> dict:
        """Produto comprado pronto para vender: cria estoque, liga o código, põe no cardápio e dá a 1ª entrada. Tudo ou nada."""
        nome = d.get("nome")
        gtin = (codigos.ler(d["codigo"]) or {}).get("gtin") if d.get("codigo") else None
        if not isinstance(nome, str) or not nome.strip() or (d.get("codigo") and not gtin):
            raise Recusado("falta o nome ou o código não foi lido")
        preco, qtd = _inteiro(d.get("preco"), "preço", 0, 10**9), _inteiro(d.get("quantidade", 0), "quantidade", 0, 10**6)
        custo, minimo = _inteiro(d.get("custo", 0), "custo", 0, 10**11), _inteiro(d.get("minimo", 0), "mínimo", 0, 10**6)
        if custo and not qtd:
            raise Recusado("custo sem quantidade")
        al, nome = d.get("alergenicos"), nome.strip()[:80]
        with self._mexer() as c:
            if gtin and c.execute("SELECT 1 FROM codigo WHERE gtin=?", (gtin,)).fetchone():
                raise Recusado("esse código já está cadastrado")
            if c.execute("SELECT 1 FROM ingrediente WHERE nome=?", (nome,)).fetchone():
                raise Recusado("já existe um produto com esse nome")
            i = c.execute("INSERT INTO ingrediente(nome,unidade,minimo) VALUES(?,'un',?)", (nome, minimo)).lastrowid
            it = c.execute("INSERT INTO item(nome,preco,categoria,descricao,alergenicos,criado) VALUES(?,?,?,?,?,?)",
                           (nome, preco, str(d.get("categoria") or "").strip()[:40], str(d.get("descricao") or "").strip()[:300],
                            al.strip()[:200] if isinstance(al, str) else None, time.time())).lastrowid
            c.execute("INSERT INTO ficha VALUES(?,?,1)", (it, i))
            if gtin:
                c.execute("INSERT INTO codigo VALUES(?,?,1)", (gtin, i))
            if qtd:
                c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,custo,quem,ts) VALUES(?,?,'compra',?,?,?)", (i, qtd, custo, quem, time.time()))
        return {"ingrediente": i, "item": it}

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
              ts: float | None = None, visita: str = "", rede: str = "") -> dict:
        """itens = [{"item": id, "qtd": n, "obs": "sem cebola"}]. confirmado=True quando é a equipe que registra; pedido vindo do
        celular do cliente fica "aguardando" o toque de alguém da casa. A mesma chave devolve o mesmo pedido.
        rede = número do pedido na rede MONAD: já pago lá, não se cobra aqui."""
        if canal not in CANAIS or not isinstance(chave, str) or not 8 <= len(chave) <= 80:
            raise Recusado("pedido inválido")
        if not isinstance(itens, list) or not 1 <= len(itens) <= 60:
            raise Recusado("o pedido precisa ter de 1 a 60 itens")
        ts = ts or time.time()
        with self._mexer() as c:
            ja = c.execute("SELECT id,visita FROM pedido WHERE chave=?", (chave,)).fetchone()
            if ja and ja["visita"] != visita:                # a chave de outro aparelho não abre o pedido dele
                raise Recusado("pedido inválido")
            if ja:
                return self._pedido(c, ja["id"])
            if visita:                                       # veio do celular do cliente
                self._vencer(c, ts)
                if c.execute("SELECT COUNT(*) FROM pedido WHERE estado='aguardando' AND mesa=?", (mesa,)).fetchone()[0] >= ESPERANDO_POR_MESA:
                    raise Recusado("esta mesa já tem pedidos esperando: chame alguém da equipe")
                if sum(x.get("qtd", 1) for x in itens if isinstance(x.get("qtd", 1), int)) > 60:
                    raise Recusado("pedido grande demais: chame alguém da equipe")
            linhas, gasto, total, sem_ficha = [], {}, 0, 0
            dia, cfg = datetime.fromtimestamp(ts).strftime("%Y-%m-%d"), self._cfg_imposto(c)
            for x in itens:
                q = _inteiro(x.get("qtd", 1), "quantidade", 1, 99)
                it = c.execute("SELECT * FROM item WHERE id=? AND ativo=1", (x.get("item"),)).fetchone()
                if not it:
                    raise Recusado("um dos itens não está mais no cardápio")
                if LUGAR[canal] not in it["onde"].split(","):
                    raise Recusado(f"não é vendido assim: {it['nome']}")
                linhas.append((it["id"], it["nome"], it["preco"], q, str(x.get("obs") or "")[:1000 if rede else 200],
                               imposto.taxa(cfg, it["imposto"], canal, dia) if cfg else None))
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
            senha = c.execute("SELECT COALESCE(MAX(senha),0)+1 FROM pedido WHERE dia=?", (dia,)).fetchone()[0]
            pid = c.execute("INSERT INTO pedido(chave,dia,senha,canal,mesa,total,custo,sem_ficha,estado,ts,visita,imp_modo,imp_como,rede) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (chave, dia, senha, canal, str(mesa)[:20], total, custo, sem_ficha,
                             "aceito" if confirmado else "aguardando", ts, visita,
                             cfg["modo"] if cfg else "", cfg["arredondar"] if cfg else "meio", rede)).lastrowid
            c.executemany("INSERT INTO linha(pedido,item,nome,preco,qtd,obs,taxa) VALUES(?,?,?,?,?,?,?)", [(pid, *x) for x in linhas])
            c.executemany("INSERT INTO movimento(ingrediente,qtd,tipo,pedido,quem,ts) VALUES(?,?,'venda',?,'pedido',?)",
                          [(ing, -q, str(pid), ts) for ing, q in gasto.items()])
            return self._pedido(c, pid)

    @staticmethod
    def _somar(c, pids) -> dict:
        """A conta de um ou mais pedidos: o que os pratos somam, o imposto por taxa e o que se paga."""
        ls = [tuple(r) for i in pids for r in c.execute(
            "SELECT p.imp_modo,p.imp_como,l.taxa,l.preco*l.qtd FROM linha l JOIN pedido p ON p.id=l.pedido WHERE p.id=?", (i,))]
        ps = imposto.partes(ls)
        pratos = sum(x[3] for x in ls)
        return {"pratos": pratos, "impostos": ps, "total": pratos + imposto.por_fora(ps)}

    @staticmethod
    def _pedido(c, pid: int) -> dict:
        """O que o cliente pode ver: sem custo. total = soma dos pratos; o imposto por fora entra na conta."""
        p = dict(c.execute("SELECT id,senha,canal,mesa,total,estado,ts,pago IS NOT NULL pago,rede<>'' rede FROM pedido WHERE id=?", (pid,)).fetchone())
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
            self._mudar(c, pid, estado, quem, usado)
            return self._pedido(c, pid)

    @staticmethod
    def _mudar(c, pid: int, estado: str, quem: str, usado: bool = False) -> None:
        c.execute("UPDATE pedido SET estado=? WHERE id=?", (estado, pid))
        if estado == "cancelado":
            agora = time.time()
            for m in c.execute("SELECT ingrediente,qtd FROM movimento WHERE pedido=? AND tipo='venda'", (str(pid),)).fetchall():
                c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,pedido,quem,ts) VALUES(?,?,'estorno',?,?,?)",
                          (m["ingrediente"], -m["qtd"], str(pid), quem, agora))
                if usado:
                    c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,pedido,quem,motivo,ts) VALUES(?,?,'perda',?,?,?,?)",
                              (m["ingrediente"], m["qtd"], str(pid), quem, "pedido cancelado depois de feito", agora))

    def _vencer(self, c, agora: float) -> None:
        for r in c.execute("SELECT id FROM pedido WHERE estado='aguardando' AND ts<?", (agora - ESPERA_ACEITE,)).fetchall():
            self._mudar(c, r["id"], "cancelado", "sem aceite a tempo")

    # ── pedido que veio da rede ─────────────────────────────────────────────
    def da_rede(self, rede: str) -> dict | None:
        r = self._ler("SELECT id,senha,estado FROM pedido WHERE rede=? AND rede<>''", rede)
        return r[0] if r else None

    def rede_mudou(self, rede: str, status: str, quer_cancelar: bool = False) -> str:
        """Traz para cá o que aconteceu lá. Devolve a situação do pedido na loja."""
        with self._mexer() as c:
            self._vencer(c, time.time())
            p = c.execute("SELECT id,senha,estado,pago,ts FROM pedido WHERE rede=? AND rede<>''", (rede,)).fetchone()
            e = p["estado"]
            if status == "cancelado" and e not in ("cancelado", "entregue"):
                e = "cancelado"
                feito = p["estado"] in ("preparando", "pronto")      # comida feita não volta para o estoque
                self._mudar(c, p["id"], e, "rede", feito)
                if feito or p["estado"] == "aceito":                 # alguém já contava com ele: avisa na tela
                    c.execute("INSERT INTO chamado(mesa,tipo,ts) VALUES(?,'cancelado',?)", (str(p["senha"]), time.time()))
            elif quer_cancelar and e in ("aceito", "preparando", "pronto") and not c.execute(
                    "SELECT 1 FROM chamado WHERE mesa=? AND tipo='quer_cancelar' AND ts>=?", (str(p["senha"]), p["ts"])).fetchone():
                # desde ESTE pedido: a senha recomeça a cada dia, e o aviso do pedido de ontem escondia o de hoje (26/12, cidade de testes)
                c.execute("INSERT INTO chamado(mesa,tipo,ts) VALUES(?,'quer_cancelar',?)", (str(p["senha"]), time.time()))      # a loja decide
            elif status == "confirmado" and e == "aguardando":       # o dono aceitou pelo app
                e = "aceito"
                self._mudar(c, p["id"], e, "rede")
            elif status in ("entregue", "concluido") and e == "pronto":
                e = "entregue"
                self._mudar(c, p["id"], e, "rede")
            if status == "concluido" and p["pago"] is None and e != "cancelado":
                conta, agora = self._somar(c, [p["id"]]), time.time()
                c.execute("UPDATE pedido SET pago=?, forma='mnda' WHERE id=?", (agora, p["id"]))
                self._registrar_conta(c, "", conta, "mnda", agora, [p["id"]])
            return e

    # ── imposto ─────────────────────────────────────────────────────────────
    @staticmethod
    def _cfg_imposto(c) -> dict | None:
        r = c.execute("SELECT valor FROM negocio WHERE chave='_imposto'").fetchone()
        return json.loads(r[0]) if r and r[0] else None

    def imposto(self, cfg: dict | None = None, tirar: bool = False) -> dict | None:
        """Lê; com cfg, troca (vale do próximo pedido em diante: o que já foi pedido guarda a taxa dele)."""
        if cfg is not None or tirar:
            try:
                v = "" if tirar else json.dumps(imposto.conferir(cfg), ensure_ascii=False)
            except ValueError:
                raise Recusado("imposto inválido") from None
            with self._mexer() as c:
                c.execute("INSERT INTO negocio VALUES('_imposto',?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (v,))
        c = self._abrir()
        try:
            return self._cfg_imposto(c)
        finally:
            c.close()

    def _classes(self) -> set[str]:
        return {x["id"] for x in (self.imposto() or {"classes": []})["classes"]}

    # ── a casa e quem entra ─────────────────────────────────────────────────
    def negocio(self, **muda) -> dict:
        """Nome, moeda (código de 3 letras), idioma e se está aberta. Sem argumentos, só lê."""
        for k, v in muda.items():
            if k not in ("nome", "moeda", "idioma", "aberta") or not isinstance(v, str) or not 1 <= len(v.strip()) <= 60:
                raise Recusado("dado do negócio inválido")
            if (k == "moeda" and not (len(v) == 3 and v.isascii() and v.isupper() and v.isalpha())) or (k == "aberta" and v not in ("sim", "nao")):
                raise Recusado(f"{k}: valor inválido")
        if muda:
            with self._mexer() as c:
                c.executemany("INSERT INTO negocio VALUES(?,?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
                              [(k, v.strip()) for k, v in muda.items()])
        return {"nome": "", "moeda": "", "idioma": "", "aberta": "nao",
                **{r["chave"]: r["valor"] for r in self._ler("SELECT * FROM negocio") if r["chave"][0] != "_"}}

    def dar_acesso(self, papel: str, nome: str) -> str:
        """Chave nova para uma mesa ou aparelho da equipe. Só o resumo dela fica guardado; para trocar, dê outra: a antiga morre."""
        if not isinstance(papel, str) or papel not in PAPEIS or not isinstance(nome, str) or not nome.strip():
            raise Recusado("acesso inválido")
        chave = secrets.token_urlsafe(18)
        with self._mexer() as c:
            c.execute("UPDATE acesso SET revogado=? WHERE papel=? AND nome=? AND revogado IS NULL", (time.time(), papel, nome.strip()[:20]))
            c.execute("INSERT INTO acesso(hash,papel,nome,criado) VALUES(?,?,?,?)",
                      (hashlib.sha256(chave.encode()).hexdigest(), papel, nome.strip()[:20], time.time()))
        return chave

    def tirar_acesso(self, papel: str, nome: str) -> bool:
        with self._mexer() as c:
            return c.execute("UPDATE acesso SET revogado=? WHERE papel=? AND nome=? AND revogado IS NULL",
                             (time.time(), papel, nome)).rowcount > 0

    def quem_e(self, chave: str) -> dict | None:
        r = self._ler("SELECT papel,nome FROM acesso WHERE hash=? AND revogado IS NULL",
                      hashlib.sha256(chave.encode()).hexdigest()) if isinstance(chave, str) and 20 <= len(chave) <= 40 else []
        return r[0] if r else None

    # ── o que o cliente vê ──────────────────────────────────────────────────
    def cardapio(self, lugar: str = "salao") -> list[dict]:
        """Itens à venda naquele lugar; "acabou" quando falta ingrediente para um."""
        c = self._abrir()
        try:
            r = [dict(x) for x in c.execute("SELECT id,nome,preco,categoria,descricao,alergenicos,mnda FROM item WHERE ativo=1 "
                                           "AND instr(','||onde||',', ?) ORDER BY categoria,id", (f",{lugar},",))]
            falta = {x[0] for x in c.execute("SELECT f.item FROM ficha f WHERE f.qtd > (SELECT COALESCE(SUM(m.qtd),0) FROM movimento m "
                                             "WHERE m.ingrediente=f.ingrediente)")}
            return [{**x, "acabou": x["id"] in falta} for x in r]
        finally:
            c.close()

    def da_visita(self, visita: str) -> list[dict]:
        """Pedidos deste aparelho nas últimas 12 h: quem usou a mesa antes não vê os de quem está agora."""
        c = self._abrir()
        try:
            return [self._pedido(c, r["id"]) for r in c.execute("SELECT id FROM pedido WHERE visita=? AND visita<>'' AND ts>? ORDER BY id",
                                                                 (visita, time.time() - 12 * 3600)).fetchall()]
        finally:
            c.close()

    def conta_da_visita(self, visita: str) -> dict:
        """O que este aparelho pediu e ainda não foi pago."""
        c = self._abrir()
        try:
            return self._somar(c, [r["id"] for r in c.execute(
                "SELECT id FROM pedido WHERE visita=? AND visita<>'' AND ts>? AND pago IS NULL AND estado<>'cancelado'",
                (visita, time.time() - 12 * 3600)).fetchall()])
        finally:
            c.close()

    def conta_do_pedido(self, pid: int) -> dict:
        c = self._abrir()
        try:
            return self._somar(c, [pid])
        finally:
            c.close()

    def tem_mesa(self, nome: str) -> bool:
        return bool(self._ler("SELECT 1 FROM acesso WHERE papel='mesa' AND nome=? AND revogado IS NULL", nome))

    def desistir(self, pid: int, visita: str) -> dict:
        """O cliente desiste enquanto ninguém aceitou."""
        with self._mexer() as c:
            p = c.execute("SELECT estado FROM pedido WHERE id=? AND visita=? AND visita<>''", (pid, visita)).fetchone()
            if not p:
                raise Recusado("pedido não encontrado")
            if p["estado"] != "aguardando":
                raise Recusado("a casa já aceitou: chame alguém da equipe")
            self._mudar(c, pid, "cancelado", "cliente")
            return self._pedido(c, pid)

    def chamar(self, mesa: str, tipo: str) -> None:
        if not isinstance(tipo, str) or tipo not in ("equipe", "conta"):
            raise Recusado("chamado inválido")
        with self._mexer() as c:                             # tocar várias vezes = um chamado só
            if not c.execute("SELECT 1 FROM chamado WHERE mesa=? AND tipo=? AND atendido IS NULL", (mesa, tipo)).fetchone():
                c.execute("INSERT INTO chamado(mesa,tipo,ts) VALUES(?,?,?)", (mesa, tipo, time.time()))

    # ── o que a equipe vê ───────────────────────────────────────────────────
    def painel(self) -> dict:
        with self._mexer() as c:
            self._vencer(c, time.time())
            ped = [self._pedido(c, r["id"]) for r in c.execute("SELECT id FROM pedido WHERE estado NOT IN ('entregue','cancelado') ORDER BY id").fetchall()]
            mesas: dict[str, list[int]] = {}
            for r in c.execute("SELECT id,mesa FROM pedido WHERE mesa<>'' AND pago IS NULL AND estado NOT IN ('cancelado','aguardando') "
                               "ORDER BY mesa,id").fetchall():
                mesas.setdefault(r["mesa"], []).append(r["id"])
            contas = [{"mesa": m, "pedidos": len(ids), **self._somar(c, ids)} for m, ids in mesas.items()]
            cham = [dict(r) for r in c.execute("SELECT id,mesa,tipo,ts FROM chamado WHERE atendido IS NULL ORDER BY id")]
            balcao = [{"pedido": r["id"], "senha": r["senha"], "canal": r["canal"], "estado": r["estado"], **self._somar(c, [r["id"]])}
                      for r in c.execute("SELECT id,senha,canal,estado FROM pedido WHERE mesa='' AND rede='' AND pago IS NULL AND estado NOT IN "
                                         "('cancelado','aguardando') ORDER BY id").fetchall()]
        return {"pedidos": ped, "contas": contas, "balcao": balcao, "chamados": cham}

    def atender(self, chamado: int) -> None:
        with self._mexer() as c:
            c.execute("UPDATE chamado SET atendido=? WHERE id=? AND atendido IS NULL", (time.time(), chamado))

    def fechar_conta(self, mesa: str, total: int, forma: str, gorjeta: int = 0) -> dict:
        """total = o que a equipe viu na tela. Se entrou pedido no meio, recusa em vez de cobrar errado."""
        if not isinstance(forma, str) or forma not in FORMAS or not isinstance(mesa, str) or not mesa:
            raise Recusado("forma de pagamento inválida")
        _inteiro(gorjeta, "gorjeta", 0, 10**9)
        with self._mexer() as c:
            abertos = c.execute("SELECT id,total,estado FROM pedido WHERE mesa=? AND pago IS NULL AND estado<>'cancelado'", (mesa,)).fetchall()
            if any(p["estado"] == "aguardando" for p in abertos):
                raise Recusado("há pedido esperando aceite nesta mesa")
            conta = self._somar(c, [p["id"] for p in abertos])
            if not abertos or conta["total"] != total:
                raise Recusado("a conta mudou: confira de novo")
            agora = time.time()
            c.executemany("UPDATE pedido SET pago=?, forma=? WHERE id=?", [(agora, forma, p["id"]) for p in abertos])
            c.execute("UPDATE chamado SET atendido=? WHERE mesa=? AND atendido IS NULL", (agora, mesa))
            n = self._registrar_conta(c, mesa, conta, forma, agora, [p["id"] for p in abertos], gorjeta)
            return {"mesa": mesa, "pedidos": len(abertos), **conta, "gorjeta": gorjeta, "recibo": n}

    def pagar_pedido(self, pid: int, total: int, forma: str, gorjeta: int = 0) -> dict:
        """Balcão, retirada e entrega: paga um pedido, antes ou depois de pronto."""
        if not isinstance(forma, str) or forma not in FORMAS:
            raise Recusado("forma de pagamento inválida")
        _inteiro(gorjeta, "gorjeta", 0, 10**9)
        with self._mexer() as c:
            if not c.execute("SELECT 1 FROM pedido WHERE id=? AND mesa='' AND rede='' AND pago IS NULL AND estado NOT IN ('cancelado','aguardando')", (pid,)).fetchone():
                raise Recusado("pedido não encontrado")
            conta = self._somar(c, [pid])
            if isinstance(total, bool) or conta["total"] != total:
                raise Recusado("a conta mudou: confira de novo")
            agora = time.time()
            c.execute("UPDATE pedido SET pago=?, forma=? WHERE id=?", (agora, forma, pid))
            return {"pedido": pid, **conta, "gorjeta": gorjeta, "recibo": self._registrar_conta(c, "", conta, forma, agora, [pid], gorjeta)}

    @staticmethod
    def _registrar_conta(c, mesa: str, conta: dict, forma: str, agora: float, pids: list[int], gorjeta: int = 0) -> int:
        """gorjeta fica separada: não é venda, não entra no imposto nem no resultado da casa."""
        return c.execute("INSERT INTO conta(mesa,total,partes,forma,ts,gorjeta,pedidos) VALUES(?,?,?,?,?,?,?)",
                         (mesa, conta["total"], json.dumps(conta["impostos"]), forma, agora, gorjeta, json.dumps(pids))).lastrowid

    # ── recibo ──────────────────────────────────────────────────────────────
    def recibo_da_casa(self, novo: dict | None = None) -> dict:
        """O que o lojista quer no recibo dele e as gorjetas que oferece (em %). Lista vazia = não se fala em gorjeta."""
        if novo is not None:
            g = novo.get("gorjetas", [])
            if not isinstance(g, list) or len(g) > 4 or not all(type(x) is int and 1 <= x <= 50 for x in g):
                raise Recusado("gorjeta inválida")
            d = {**{k: str(novo.get(k) or "").strip()[:n] for k, n in (("cabecalho", 200), ("registro", 60), ("rodape", 200))}, "gorjetas": sorted(set(g))}
            with self._mexer() as c:
                c.execute("INSERT INTO negocio VALUES('_recibo',?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (json.dumps(d, ensure_ascii=False),))
        r = self._ler("SELECT valor FROM negocio WHERE chave='_recibo'")
        return json.loads(r[0]["valor"]) if r else {"cabecalho": "", "registro": "", "rodape": "", "gorjetas": []}

    def recibo(self, n: int) -> dict:
        r = self._ler("SELECT id numero,mesa,total,partes,forma,ts,gorjeta,pedidos FROM conta WHERE id=?", n)
        if not r:
            raise Recusado("recibo não encontrado")
        r = r[0]
        pids, partes = json.loads(r.pop("pedidos")), json.loads(r.pop("partes"))
        itens: dict[tuple, int] = {}
        for p in pids:
            for x in self._ler("SELECT nome,preco,qtd FROM linha WHERE pedido=?", p):
                itens[(x["nome"], x["preco"])] = itens.get((x["nome"], x["preco"]), 0) + x["qtd"]
        return {**r, "itens": [{"nome": a, "preco": b, "qtd": q, "total": b * q} for (a, b), q in itens.items()],
                "pratos": sum(b * q for (_, b), q in itens.items()), "impostos": partes, "pago": r["total"] + r["gorjeta"],
                "senhas": [x["senha"] for p in pids for x in self._ler("SELECT senha FROM pedido WHERE id=?", p)], **self.recibo_da_casa()}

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
            imp: dict[tuple, dict] = {}                        # das contas pagas no período, já arredondadas como foram cobradas
            for r in c.execute("SELECT partes FROM conta WHERE ts>=? AND ts<?", (inicio, fim)):
                for p in json.loads(r["partes"]):
                    a = imp.setdefault((p["modo"], p["taxa"]), {**p, "sobre": 0, "imposto": 0})
                    a["sobre"] += p["sobre"]
                    a["imposto"] += p["imposto"]
            gorj = c.execute("SELECT COALESCE(SUM(gorjeta),0) FROM conta WHERE ts>=? AND ts<?", (inicio, fim)).fetchone()[0]
            return {"gorjetas": gorj, "impostos": [imp[k] for k in sorted(imp)], "pedidos": v["n"], "vendas": v["t"], "custo": v["k"], "perdas": perdas,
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
