# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Imposto: cada país do seu jeito, a mudança com data entra sozinha e conta antiga não muda."""
import sqlite3
import time
from datetime import datetime

import pytest

from core.estabelecimento import imposto as I
from core.estabelecimento.casa import Casa, Recusado
from tests.test_estabelecimento_portas import VA, Mundo

JP = {k: v for k, v in I.SUGESTOES["JP"].items() if k not in ("fonte", "conferido")}
NY = {"modo": "fora", "classes": [{"id": "geral", "aqui": [["", 8875]], "levar": [["", 8875]]}, {"id": "isento", "aqui": [["", 0]], "levar": [["", 0]]}]}


def em(dia):
    return datetime.fromisoformat(dia + "T12:00").timestamp()


def pedir(c, k, itens, canal="mesa", dia=None, mesa="1"):
    return c.pedir(f"chave-{k:06}", canal, [{"item": i, "qtd": q} for i, q in itens], mesa=mesa, confirmado=True, ts=em(dia) if dia else None)


def taxas(c, pid):
    return [r["taxa"] for r in c._ler("SELECT taxa FROM linha WHERE pedido=? ORDER BY rowid", pid)]


@pytest.fixture
def c(tmp_path):
    return Casa(tmp_path / "x.db")


def test_sem_imposto_nada_muda(c):
    i = c.item("Prato", 1000)
    pedir(c, 1, [(i, 2)])
    (k,) = c.painel()["contas"]
    assert (k["total"], k["pratos"], k["impostos"]) == (2000, 2000, [])


def test_japao_aqui_levar_bebida_e_a_mudanca_de_2027(c):
    c.imposto(JP)
    p, b = c.item("カツサンド", 980), c.item("ビール", 600)
    c.mudar_item(b, imposto="alcool")
    casos = [("mesa", "2026-12-31", [10000, 10000]), ("retirada", "2027-03-31", [8000, 10000]), ("retirada", "2027-04-01", [1000, 10000]),
             ("entrega", "2029-03-31", [1000, 10000]), ("retirada", "2029-04-01", [8000, 10000]), ("mesa", "2027-04-01", [10000, 10000])]
    for n, (canal, dia, quer) in enumerate(casos):
        assert taxas(c, pedir(c, n, [(p, 1), (b, 1)], canal, dia)["id"]) == quer, (canal, dia)


def test_dentro_o_total_e_o_preco_do_cardapio(c):
    c.imposto(JP)
    pedir(c, 1, [(c.item("定食", 1100), 1)])
    (k,) = c.painel()["contas"]
    assert k["total"] == 1100 and k["impostos"] == [{"modo": "dentro", "taxa": 10000, "sobre": 1100, "imposto": 100}]


def test_fora_soma_uma_vez_na_conta_inteira(c):
    c.imposto(NY)
    a, z = c.item("Soup", 333), c.item("Gift card", 500)
    c.mudar_item(z, imposto="isento")
    for n in range(3):
        pedir(c, n, [(a, 1)])
    pedir(c, 9, [(z, 1)])
    (k,) = c.painel()["contas"]
    assert [p["imposto"] for p in k["impostos"]] == [0, 89]           # 999 × 8,875% = 88,66; por pedido daria 30 × 3 = 90
    assert k["pratos"] == 1499 and k["total"] == 1588
    with pytest.raises(Recusado):
        c.fechar_conta("1", 1499, "cartao")                            # sem o imposto a conta não fecha
    assert c.fechar_conta("1", 1588, "cartao")["total"] == 1588
    assert sum(p["imposto"] for p in c.resultado(0, time.time() + 9)["impostos"]) == 89


def test_trocar_a_taxa_nao_muda_o_que_ja_foi_pedido(c):
    c.imposto(NY)
    i = c.item("Soup", 10000)
    pedir(c, 1, [(i, 1)])
    c.imposto({"modo": "fora", "classes": [{"id": "geral", "aqui": [["", 20000]], "levar": [["", 20000]]}]})
    assert c.painel()["contas"][0]["total"] == 10888
    c.imposto(tirar=True)
    assert c.imposto() is None and c.painel()["contas"][0]["total"] == 10888
    pedir(c, 2, [(i, 1)], mesa="2")
    assert c.painel()["contas"][1]["total"] == 10000


@pytest.mark.parametrize("como,quer", [("baixo", 88), ("meio", 89), ("cima", 89)])
def test_arredondar(como, quer):
    assert I.partes([("fora", como, 8875, 999)])[0]["imposto"] == quer
    assert I.partes([("fora", como, 10000, 1000)])[0]["imposto"] == 100
    assert I.partes([("fora", "meio", 10000, 1005)])[0]["imposto"] == 101


@pytest.mark.parametrize("x", [1, [], {}, {"modo": "x"}, {**NY, "classes": []}, {**NY, "arredondar": "x"}, {**NY, "classes": NY["classes"][:1] * 2},
                               *({**NY, "classes": [{"id": "a", "levar": [["", 1]], "aqui": t}]} for t in (
                                   [], [["", -1]], [["", 100001]], [["", True]], [["", 8.8]], [["2027-04-01", 1]], [["", 1], ["2027-4-1", 2]],
                                   [["", 1], ["2027-13-01", 2]], [["", 1], ["2028-01-01", 2], ["2027-01-01", 3]], [["", 1], ["", 2]], "ab", [1]))])
def test_configuracao_torta_e_recusada(c, x):
    with pytest.raises(Recusado):
        c.imposto(x)
    assert c.imposto() is None


def test_casa_antiga_abre_e_continua(tmp_path):
    c = Casa(tmp_path / "v.db")
    i = c.item("Prato", 700)
    pedir(c, 1, [(i, 1)])
    b = sqlite3.connect(tmp_path / "v.db")
    for t, col in (("item", "imposto"), ("linha", "taxa"), ("pedido", "imp_modo"), ("pedido", "imp_como")):
        b.execute(f"ALTER TABLE {t} DROP COLUMN {col}")
    b.execute("DROP TABLE conta")
    b.commit()
    b.close()
    c = Casa(tmp_path / "v.db")
    pedir(c, 2, [(i, 1)])
    assert c.fechar_conta("1", 1400, "dinheiro")["impostos"] == []


def test_pela_porta_do_dono_ao_cliente(tmp_path):
    m = Mundo(tmp_path)
    assert m.cli("cardapio", m.m1).get_json()["imposto"] == ""
    r = m.d("imposto", pais="jp")
    assert r["imposto"] is None and r["sugestao"]["fonte"].startswith("https://www.nta.go.jp/")
    m.d("imposto", imposto=NY)
    assert m.cli("cardapio", m.m1).get_json()["imposto"] == "fora"
    assert "_imposto" not in m.d("ver")["negocio"] and m.d("ver")["imposto"]["modo"] == "fora"
    m.pede()
    k = m.cli("pedidos", m.m1, VA).get_json()["conta"]
    assert (k["pratos"], k["total"]) == (1500, 1633)
    assert m.cli("pedidos", m.m1, "b" * 40).get_json()["conta"]["total"] == 0
    assert not m.dono(f"{m.casa}/imposto", imposto={"modo": "x"})["ok"]
    assert not m.dono(f"{m.casa}/mudar_item", item=m.item, imposto="inventada")["ok"]
    assert not m.dono(f"{m.casa}/imposto", quem="OUTRO", tirar=True)["ok"]
    m.d("imposto", tirar=True)
    assert m.d("ver")["imposto"] is None


def test_cerveja_bipada_ja_entra_com_o_tipo_certo(tmp_path):
    m = Mundo(tmp_path)
    m.d("imposto", imposto=JP)
    novo = {"nome": "ビール", "preco": 600, "codigo": "4901234567894"}
    assert not m.dono(f"{m.casa}/revenda", **novo, imposto="inventado")["ok"] and len(m.d("ver")["itens"]) == 1      # recusou antes de criar
    m.d("revenda", **novo, imposto="alcool")
    m.d("item", nome="酒", preco=500, imposto="alcool")
    m.d("item", nome="水", preco=100)
    assert {i["nome"]: i["imposto"] for i in m.d("ver")["itens"]} == {"Sanduíche": "", "ビール": "alcool", "酒": "alcool", "水": ""}


def test_recibo_com_gorjeta_separada_da_venda(tmp_path):
    from core.estabelecimento.casa import Casa
    c = Casa(tmp_path / "r.db")
    c.imposto(NY)
    i = c.item("Burger", 1250)
    c.recibo_da_casa({"cabecalho": "12 Main St", "registro": "TAX 99", "rodape": "Thanks!", "gorjetas": [20, 15, 15]})
    ped = [c.pedir(f"chave-{k:05}", "garcom", [{"item": i, "qtd": k}], mesa="4", confirmado=True) for k in (1, 2)]
    total = c.painel()["contas"][0]["total"]
    r = c.fechar_conta("4", total, "cartao", gorjeta=600)
    x = c.recibo(r["recibo"])
    assert x["itens"] == [{"nome": "Burger", "preco": 1250, "qtd": 3, "total": 3750}] and x["senhas"] == [p["senha"] for p in ped]
    assert (x["pratos"], x["total"], x["gorjeta"], x["pago"]) == (3750, total, 600, total + 600) and total == 3750 + x["impostos"][0]["imposto"]
    assert (x["cabecalho"], x["registro"], x["rodape"], x["gorjetas"], x["mesa"], x["forma"]) == ("12 Main St", "TAX 99", "Thanks!", [15, 20], "4", "cartao")
    for p in ped:
        for e in ("preparando", "pronto", "entregue"):
            c.andar(p["id"], e, "x")
    s = c.resultado(0, 9e9)
    assert (s["vendas"], s["gorjetas"], s["margem"]) == (3750, 600, 3750)
    from core.estabelecimento.casa import Recusado
    p = c.pedir("chave-99999", "balcao", [{"item": i}], confirmado=True)
    for g in (-1, 1.5, "5", True, None, 10**10):
        with pytest.raises(Recusado):
            c.pagar_pedido(p["id"], c.conta_do_pedido(p["id"])["total"], "dinheiro", g)
    for g in ("15", [0], [51], [True], [1.5], [1, 2, 3, 4, 5]):
        with pytest.raises(Recusado):
            c.recibo_da_casa({"gorjetas": g})
    with pytest.raises(Recusado):
        c.recibo(999)
