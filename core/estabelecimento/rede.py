# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Várias lojas do mesmo dono (26/12/2026, etapas 11 e 12 de docs/plano_estabelecimentos.md).

Cada filial tem o próprio banco e vende sozinha se a rede cair; aqui só se junta o que elas dizem. O produto é o mesmo em todas pelo código de barras.
Transferência mexe em dois bancos, então cada lado grava o seu de uma vez só e com o número do envio: se a luz cair no meio, a mercadoria fica
"a caminho" e a chegada pode ser repetida sem contar duas vezes.
"""
from __future__ import annotations

import time
import uuid

from core.estabelecimento import codigos
from core.estabelecimento.casa import Casa, Recusado, _inteiro


class Rede:
    def __init__(self, filiais: dict[str, dict]):
        """{"centro": {"casa": Casa, "regiao": "Osaka"}}"""
        self.filiais = filiais

    def _casa(self, nome: str) -> Casa:
        if nome not in self.filiais:
            raise Recusado("filial não encontrada")
        return self.filiais[nome]["casa"]

    @staticmethod
    def _gtin(texto: str) -> str:
        g = (codigos.ler(texto) or {}).get("gtin")
        if not g:
            raise Recusado("não consegui ler esse código — tente de novo")
        return g

    # ── estoque da rede ─────────────────────────────────────────────────────
    def onde_tem(self, texto: str) -> list[dict]:
        """Embalagens inteiras em cada filial, da que tem mais para a que tem menos. Filial que não respondeu aparece com saldo None."""
        g, r = self._gtin(texto), []
        for nome, f in self.filiais.items():
            try:
                p = f["casa"].por_codigo(g)
                saldo = f["casa"].saldo(p["ingrediente"]) // p["fator"] if p else 0
            except Exception:                                # sem contato ≠ sem estoque
                saldo = None
            r.append({"filial": nome, "regiao": f.get("regiao", ""), "saldo": saldo})
        return sorted(r, key=lambda x: -1 if x["saldo"] is None else x["saldo"], reverse=True)

    # ── transferência ───────────────────────────────────────────────────────
    def enviar(self, origem: str, destino: str, texto: str, embalagens: int, quem: str, chave: str | None = None) -> str:
        """Sai da origem e fica a caminho. A mesma chave não envia duas vezes."""
        a, b, g = self._casa(origem), self._casa(destino), self._gtin(texto)
        _inteiro(embalagens, "quantidade", 1, 10**5)
        if origem == destino or not quem:
            raise Recusado("transferência inválida")
        p, d = a.por_codigo(g), b.por_codigo(g)
        if not p or not d:
            raise Recusado("cadastre o produto nas duas lojas antes")
        if (p["fator"], p["unidade"]) != (d["fator"], d["unidade"]):
            raise Recusado("a embalagem está cadastrada diferente nas duas lojas")
        chave, qtd = chave or uuid.uuid4().hex, embalagens * p["fator"]
        with a._mexer() as c:
            ja = c.execute("SELECT destino,gtin,embalagens FROM envio WHERE id=?", (chave,)).fetchone()
            if ja:
                if tuple(ja) != (destino, g, embalagens):
                    raise Recusado("esse número de envio já foi usado")
                return chave
            if a._saldo(c, p["ingrediente"]) < qtd:
                raise Recusado("não há tudo isso no estoque")
            agora = time.time()
            c.execute("INSERT INTO envio VALUES(?,?,?,?,?,?,?)",
                      (chave, destino, g, embalagens, a._custo(c, p["ingrediente"], qtd), quem, agora))
            c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,pedido,quem,motivo,ts) VALUES(?,?,'enviado',?,?,?,?)",
                      (p["ingrediente"], -qtd, chave, quem, f"para {destino}", agora))
        return chave

    def chegou(self, origem: str, chave: str, embalagens: int, quem: str, motivo: str = "") -> dict:
        """Conferência na chegada. Veio menos: a falta fica registrada, com motivo. Repetir não soma de novo."""
        e = self._casa(origem)._ler("SELECT * FROM envio WHERE id=?", chave)
        if not e or not quem:
            raise Recusado("envio não encontrado")
        e = e[0]
        _inteiro(embalagens, "quantidade", 0, e["embalagens"])
        falta = e["embalagens"] - embalagens
        if falta and not motivo.strip():
            raise Recusado("faltou mercadoria: diga o motivo")
        b = self._casa(e["destino"])
        p = b.por_codigo(e["gtin"])
        if not p:
            raise Recusado("produto não cadastrado nesta loja")
        with b._mexer() as c:
            ja = c.execute("SELECT embalagens,falta FROM chegada WHERE id=?", (chave,)).fetchone()
            if ja:
                return {"entrou": ja["embalagens"], "falta": ja["falta"], "repetido": True}
            agora = time.time()
            c.execute("INSERT INTO chegada VALUES(?,?,?,?,?,?,?)", (chave, origem, embalagens, falta, motivo.strip()[:200], quem, agora))
            if embalagens:
                c.execute("INSERT INTO movimento(ingrediente,qtd,tipo,custo,pedido,quem,motivo,ts) VALUES(?,?,'recebido',?,?,?,?,?)",
                          (p["ingrediente"], embalagens * p["fator"], e["custo"] * embalagens // e["embalagens"], chave, quem,
                           f"de {origem}", agora))
        return {"entrou": embalagens, "falta": falta, "repetido": False}

    def a_caminho(self) -> list[dict]:
        """O que saiu e ainda não foi conferido na chegada."""
        chegaram = {x["id"] for f in self.filiais.values() for x in f["casa"]._ler("SELECT id FROM chegada")}
        return [{**e, "origem": n} for n, f in self.filiais.items() for e in f["casa"]._ler("SELECT * FROM envio ORDER BY ts")
                if e["id"] not in chegaram]

    # ── vendas por região ───────────────────────────────────────────────────
    def por_regiao(self, texto: str, inicio: float, fim: float) -> list[dict]:
        """Embalagens vendidas por região. A ordem é por loja e por dia COM estoque: mais lojas ou falta de produto não distorcem."""
        g, r = self._gtin(texto), {}
        for f in self.filiais.values():
            casa = f["casa"]
            p = casa.por_codigo(g)
            if not p:
                continue
            movs = casa._ler("SELECT qtd,tipo,ts FROM movimento WHERE ingrediente=? AND ts<? ORDER BY ts,id", p["ingrediente"], fim)
            x = r.setdefault(f.get("regiao", ""), {"regiao": f.get("regiao", ""), "lojas": 0, "vendidos": 0.0, "dias_com": 0, "dias_sem": 0})
            x["lojas"] += 1
            x["vendidos"] -= sum(m["qtd"] for m in movs if m["ts"] >= inicio and m["tipo"] in ("venda", "estorno")) / p["fator"]
            saldo, i = 0, 0
            while i < len(movs) and movs[i]["ts"] < inicio:
                saldo += movs[i]["qtd"]
                i += 1
            dias = max(1, round((fim - inicio) / 86400))
            for d in range(1, dias + 1):
                ate, teve = fim if d == dias else inicio + d * 86400, saldo > 0
                while i < len(movs) and movs[i]["ts"] < ate:
                    saldo += movs[i]["qtd"]
                    teve = teve or saldo > 0
                    i += 1
                x["dias_com" if teve else "dias_sem"] += 1
        for x in r.values():
            x["por_loja_dia"] = round(x["vendidos"] / x["dias_com"], 2) if x["dias_com"] else None      # None = nunca teve para vender
        return sorted(r.values(), key=lambda x: -1 if x["por_loja_dia"] is None else x["por_loja_dia"], reverse=True)
