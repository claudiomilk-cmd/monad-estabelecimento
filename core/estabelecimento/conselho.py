# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""O assistente da loja (26/12/2026): pergunta para entender o negócio, sugere como montar e, depois, lê os números DESTA loja.

Roda no servidor do lojista; nada sai daqui. Só sugere: quem muda alguma coisa é o lojista. Cada conclusão leva de onde saiu (quantos pedidos, quantos
dias), e com pouca história não conclui nada. Devolve códigos e números; o texto, em cada idioma, é do app.
"""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import datetime

from core.estabelecimento.casa import Casa, Recusado

PERGUNTAS = (                              # id, respostas, aceita várias
    ("ramo", ("restaurante", "lanche", "mercado", "farmacia", "loja", "outro"), False),
    ("atende", ("salao", "levar", "entrega"), True),
    ("equipe", ("sozinho", "poucos", "muitos"), False),
    ("dor", ("estoque", "fila", "lucro", "clientes", "desperdicio"), True),
    ("meta", ("vender", "gastar", "tempo", "crescer"), False),
)
JANELA = 28                                # dias
MIN_DIAS, MIN_PEDIDOS = 14, 30             # menos que isto = ainda aprendendo


def respostas(casa: Casa, novas: dict | None = None) -> dict:
    if novas is not None:
        certas = {}
        for i, ops, varias in PERGUNTAS:
            v = novas.get(i)
            if v is None:
                continue
            v = v if isinstance(v, list) else [v]
            if not all(isinstance(x, str) and x in ops for x in v) or (len(v) != 1 and not varias):
                raise Recusado("pedido inválido")
            certas[i] = [x for x in ops if x in v]
        with casa._mexer() as c:
            c.execute("INSERT INTO negocio VALUES('_conversa',?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor", (json.dumps(certas),))
    r = casa._ler("SELECT valor FROM negocio WHERE chave='_conversa'")
    return json.loads(r[0]["valor"]) if r else {}


def sugestoes(casa: Casa, r: dict, funcoes: int = 0, ponte: bool = False) -> list[str]:
    """O que falta montar para este negócio, na ordem que mais ajuda. O que já está feito não aparece."""
    if not r:
        return []
    itens, atende, dor = casa._ler("SELECT id,imposto,onde FROM item WHERE ativo=1"), r.get("atende", []), r.get("dor", [])
    tem = {x["papel"] for x in casa._ler("SELECT papel FROM acesso WHERE revogado IS NULL")}
    codigos_, fichas = casa._ler("SELECT COUNT(*) n FROM codigo")[0]["n"], casa._ler("SELECT COUNT(*) n FROM ficha")[0]["n"]
    minimos = casa._ler("SELECT COUNT(*) n FROM ingrediente WHERE minimo>0")[0]["n"]
    s = []
    if not itens:
        s.append("produtos_bipando" if set(r.get("ramo", [])) & {"mercado", "farmacia", "loja"} else "produtos_receita")
    elif not codigos_ and set(r.get("ramo", [])) & {"mercado", "farmacia", "loja"}:
        s.append("produtos_bipando")
    if itens and len(atende) in (1, 2) and all(x["onde"] == "salao,levar,entrega" for x in itens):
        s.append("onde_vende")
    if "salao" in atende and "mesa" not in tem and set(r.get("ramo", [])) & {"restaurante", "lanche"}:
        s.append("mesas_qr")
    if r.get("equipe") and r["equipe"] != ["sozinho"] and not funcoes and not tem - {"mesa"}:
        s.append("aparelhos")
    if "entrega" in atende and not ponte:
        s.append("ponte")
    if "estoque" in dor and not minimos:
        s.append("minimos")
    if "lucro" in dor and itens and not fichas:
        s.append("receitas")
    if "desperdicio" in dor and not casa._ler("SELECT 1 FROM movimento WHERE tipo='perda' LIMIT 1"):
        s.append("perdas")
    if itens and not casa.imposto():
        s.append("imposto")
    return s


def analisar(casa: Casa, agora: float | None = None) -> dict:
    """O que os números dos últimos 28 dias dizem. Só fala do que tem prova suficiente."""
    agora = agora or time.time()
    ini = agora - JANELA * 86400
    ped = casa._ler("SELECT id,canal,total,ts FROM pedido WHERE estado='entregue' AND ts>=? AND ts<?", ini, agora)
    lin = casa._ler("SELECT l.pedido,l.item,l.nome,l.preco,l.qtd FROM linha l JOIN pedido p ON p.id=l.pedido WHERE p.estado='entregue' AND p.ts>=? AND p.ts<?",
                    ini, agora)
    dias: dict[str, int] = defaultdict(int)
    horas: Counter = Counter()
    for p in ped:
        t = datetime.fromtimestamp(p["ts"])
        dias[t.strftime("%Y-%m-%d")] += p["total"]
        horas[t.hour] += 1
    n, abertos = len(ped), len(dias)
    base = {"pedidos": n, "dias": abertos, "janela": JANELA}
    if abertos < MIN_DIAS or n < MIN_PEDIDOS:
        return {**base, "aprendendo": True, "faltam_dias": max(0, MIN_DIAS - abertos), "faltam_pedidos": max(0, MIN_PEDIDOS - n), "achados": []}
    a: list[dict] = []
    media = sum(dias.values()) / abertos                       # só dias em que a loja vendeu: folga não é dia fraco
    por_dia: dict[int, list[int]] = defaultdict(list)
    for d, v in dias.items():
        por_dia[datetime.strptime(d, "%Y-%m-%d").weekday()].append(v)
    med = {w: sum(v) / len(v) for w, v in por_dia.items() if len(v) >= 3}
    if media and len(med) >= 2:
        fraco, forte = min(med, key=med.get), max(med, key=med.get)
        if med[fraco] < media * .75:
            a.append({"tipo": "dia_fraco", "dia": fraco, "pct": round(100 - 100 * med[fraco] / media), "vezes": len(por_dia[fraco])})
        if med[forte] > media * 1.25:
            a.append({"tipo": "dia_forte", "dia": forte, "pct": round(100 * med[forte] / media - 100), "vezes": len(por_dia[forte])})
    h, q = horas.most_common(1)[0]
    if q >= n * .2:
        a.append({"tipo": "hora_pico", "hora": h, "pct": round(100 * q / n)})
    vend, junto, em = Counter(), Counter(), Counter()
    nomes: dict[int, str] = {}
    cestas: dict[int, set] = defaultdict(set)
    for x in lin:
        vend[x["item"]] += x["qtd"]
        nomes[x["item"]] = x["nome"]
        cestas[x["pedido"]].add(x["item"])
    for c in cestas.values():
        c = sorted(c)
        em.update(c)
        junto.update((x, y) for i, x in enumerate(c) for y in c[i + 1:])
    c = casa._abrir()
    try:
        sobra = {}
        for it in c.execute("SELECT id,nome,preco,criado FROM item WHERE ativo=1").fetchall():
            nomes[it["id"]] = it["nome"]
            if not vend[it["id"]]:
                if it["criado"] < ini:
                    a.append({"tipo": "parado", "nome": it["nome"]})
                continue
            fic = c.execute("SELECT ingrediente,qtd FROM ficha WHERE item=?", (it["id"],)).fetchall()
            custos = [Casa._custo(c, f["ingrediente"], f["qtd"]) for f in fic]
            if fic and all(custos) and it["preco"]:            # ingrediente sem custo anotado: não dá para falar de lucro
                sobra[it["id"]] = it["preco"] - sum(custos)
                pct = round(100 * sobra[it["id"]] / it["preco"])
                if pct < 25 and vend[it["id"]] >= 10:
                    a.append({"tipo": "margem_baixa", "nome": it["nome"], "pct": pct, "vendidos": vend[it["id"]]})
        perdas = [(Casa._custo(c, r["ingrediente"], -r["q"]), r["nome"]) for r in c.execute(
            "SELECT m.ingrediente, SUM(m.qtd) q, i.nome FROM movimento m JOIN ingrediente i ON i.id=m.ingrediente WHERE m.tipo='perda' AND m.ts>=? AND m.ts<? "
            "GROUP BY m.ingrediente", (ini, agora)).fetchall()]
    finally:
        c.close()
    if sobra:
        i = max(sobra, key=lambda k: sobra[k] * vend[k])
        if sobra[i] > 0:
            a.append({"tipo": "campeao", "nome": nomes[i], "vendidos": vend[i], "valor": sobra[i] * vend[i]})
    tot, total = sum(p[0] for p in perdas), sum(p["total"] for p in ped)
    if tot > total * .03:
        v, nome = max(perdas)
        a.append({"tipo": "perda_alta", "nome": nome, "valor": v, "pct": round(100 * tot / total)})
    for (x, y), k in junto.most_common(1):
        if k >= 8 and k >= .3 * min(em[x], em[y]) and max(em[x], em[y]) < .8 * n:      # item que quase todos levam combina com tudo: não diz nada
            a.append({"tipo": "juntos", "nome": nomes[x], "outro": nomes[y], "vezes": k})
    ordem = ("margem_baixa", "perda_alta", "dia_fraco", "campeao", "juntos", "hora_pico", "dia_forte", "parado")
    a.sort(key=lambda z: ordem.index(z["tipo"]))
    return {**base, "aprendendo": False, "medio": round(total / n), "canais": dict(Counter(p["canal"] for p in ped)),
            "achados": [z for z in a if z["tipo"] != "parado"][:8] + [z for z in a if z["tipo"] == "parado"][:3]}
