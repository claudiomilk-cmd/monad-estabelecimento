# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.estabelecimento.casa import Casa, Recusado


@pytest.fixture
def casa(tmp_path):
    c = Casa(tmp_path / "x.db")
    c.pao = c.ingrediente("Pão", "un", minimo=10)
    c.carne = c.ingrediente("Carne", "g", minimo=1000, dias_entrega=2)
    c.movimentar(c.pao, 100, "compra", "dono", custo=5000)          # 50 centavos cada
    c.movimentar(c.carne, 18000, "compra", "dono", custo=72000)     # 4 centavos o grama
    c.burger = c.item("X-burger", 2590, {c.pao: 1, c.carne: 180})
    return c


def ped(c, k, q=1, **x):
    return c.pedir(f"chave-{k:06}", "mesa", [{"item": c.burger, "qtd": q}], **x)


def test_200_ao_mesmo_tempo_nada_perdido_duplicado_nem_vendido_sem_estoque(casa):
    """Estoque dá para 100. 200 clientes pedem juntos, cada um toca duas vezes."""
    def um(k):
        try:
            return ped(casa, k // 2)["id"]
        except Recusado as e:
            return str(e)
    with ThreadPoolExecutor(24) as ex:
        r = list(ex.map(um, range(400)))
    ids = [x for x in r if isinstance(x, int)]
    assert len(set(ids)) == 100 and len(ids) == 200                  # o segundo toque devolveu o mesmo pedido
    assert all(x.startswith("acabou") for x in r if isinstance(x, str))
    assert casa.saldo(casa.pao) == 0 and casa.saldo(casa.carne) == 0
    assert sorted(x["senha"] for x in casa._ler("SELECT senha FROM pedido")) == list(range(1, 101))


def test_o_preco_e_da_casa_e_o_cliente_nao_ve_custo(casa):
    p = casa.pedir("chave-abc1", "mesa", [{"item": casa.burger, "qtd": 2, "preco": 1, "nome": "grátis"}])
    assert p["total"] == 5180 and p["estado"] == "aguardando" and "custo" not in p


@pytest.mark.parametrize("q", [0, -1, 1.5, float("nan"), "2", True, None, 100])
def test_quantidade_estranha_e_recusada(casa, q):
    with pytest.raises(Recusado):
        ped(casa, 1, q)
    assert casa.saldo(casa.pao) == 100


def test_livro_nao_muda_nem_apaga(casa):
    c = casa._abrir()
    for sql in ("UPDATE movimento SET qtd=999", "DELETE FROM movimento"):
        with pytest.raises(sqlite3.DatabaseError):
            c.execute(sql)


def test_cancelar_devolve_ou_vira_perda(casa):
    a, b = ped(casa, 1, confirmado=True), ped(casa, 2, confirmado=True)
    casa.andar(a["id"], "cancelado", "garçom")
    assert casa.saldo(casa.pao) == 99
    casa.andar(b["id"], "preparando", "cozinha")
    casa.andar(b["id"], "cancelado", "garçom", usado=True)
    assert casa.saldo(casa.pao) == 99
    with pytest.raises(Recusado):
        casa.andar(b["id"], "cancelado", "garçom")                    # cancelar de novo não devolve em dobro
    r = casa.resultado(0, time.time() + 1)
    assert r["vendas"] == 0 and r["perdas"] == 50 + 720


def test_resultado_centavo_a_centavo(casa):
    casa.agua = casa.item("Água", 500)                                # sem ficha: avisa que falta custo
    for k in range(3):
        p = ped(casa, k, confirmado=True)
        for e in ("preparando", "pronto", "entregue"):
            casa.andar(p["id"], e, "equipe")
    p = casa.pedir("chave-agua", "balcao", [{"item": casa.agua}], confirmado=True)
    for e in ("preparando", "pronto", "entregue"):
        casa.andar(p["id"], e, "equipe")
    r = casa.resultado(0, time.time() + 1)
    assert r == {"gorjetas": 0, "impostos": [], "pedidos": 4, "vendas": 3 * 2590 + 500, "custo": 3 * 770, "perdas": 0, "margem": 3 * 2590 + 500 - 3 * 770,
                 "pedidos_sem_custo_completo": 1}


def test_nao_pula_etapa(casa):
    p = ped(casa, 1)
    with pytest.raises(Recusado):
        casa.andar(p["id"], "entregue", "x")


def test_movimento_invalido(casa):
    for a in ((casa.pao, 5, "venda", "x"), (casa.pao, -5, "compra", "x"), (casa.pao, 5, "perda", "x"), (casa.pao, 5, "ajuste", "x"),
              (casa.pao, -500, "perda", "x"), (casa.pao, 0, "compra", "x"), (casa.pao, 5, "compra", "")):
        with pytest.raises(Recusado):
            casa.movimentar(*a)


def test_avisa_antes_de_acabar_e_admite_quando_nao_sabe(tmp_path):
    c = Casa(tmp_path / "y.db")
    agora = time.time()
    leite = c.ingrediente("Leite", "ml", minimo=0, dias_entrega=2)
    cafe = c.item("Café", 500, {leite: 100})
    c.movimentar(leite, 28 * 1000 + 3000, "compra", "dono", ts=agora - 29 * 86400)
    for d in range(28, 0, -1):                                        # 1 litro por dia, 28 dias; sobram 3 litros
        c.pedir(f"chave-dia-{d}", "balcao", [{"item": cafe, "qtd": 10}], ts=agora - d * 86400 + 60)
    a = c.avisos(agora)
    assert a and a[0]["nome"] == "Leite" and a[0]["dias"] in (2, 3) and not a[0]["aprendendo"]
    novo = Casa(tmp_path / "z.db")
    x = novo.ingrediente("Sal", "g", minimo=100)
    novo.movimentar(x, 50, "compra", "dono")
    assert novo.avisos()[0]["aprendendo"] and novo.avisos()[0]["dias"] is None


def test_codigo_de_barras_da_entrada_e_acha_o_que_vender(tmp_path):
    c = Casa(tmp_path / "c.db")
    agua = c.ingrediente("Água 500 ml", "un")
    venda = c.item("Água 500 ml", 400, {agua: 1})
    c.item("Combo água + pão", 900, {agua: 1, c.ingrediente("Pão", "un"): 1})
    c.ligar_codigo("4006381333931", agua)
    c.ligar_codigo("14006381333938", agua, fator=12)                  # a caixa tem código próprio
    assert c.receber("14006381333938", 2, 2400, "dono")["saldo"] == 24
    assert c.receber("4006381333931", 1, 100, "dono")["entrou"] == 1
    assert [i["id"] for i in c.por_codigo("4006381333931")["itens"]] == [venda]
    assert c.por_codigo("96385074") is None
    with pytest.raises(Recusado):
        c.receber("96385074", 1, 0, "dono")
    with pytest.raises(Recusado):
        c.ligar_codigo("4006381333931", c.ingrediente("Suco", "un"))   # um código não pode ser de dois produtos
    with pytest.raises(Recusado):
        c.ligar_codigo("4006381333932", agua)
