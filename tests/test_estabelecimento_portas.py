# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Etapa 2: o que cada chave abre e, principalmente, o que não abre."""

import pytest
from flask import Flask, request

from core.estabelecimento import casa as K
from core.estabelecimento.portas import portas

VA, VB = "a" * 40, "b" * 40


class Mundo:
    def __init__(self, pasta):
        app = Flask(__name__)
        self.bp = portas(pasta, lambda: request.headers.get("X-Teste-Assinou"))
        app.register_blueprint(self.bp)
        self.c = app.test_client()
        self.casa = self.dono("criar", nome="Cantina", moeda="BRL")["casa"]
        self.d("negocio", aberta="sim")
        pao = self.d("ingrediente", nome="Pão", unidade="un")["id"]
        self.d("movimento", ingrediente=pao, qtd=50, tipo="compra", custo=2500)
        self.item = self.d("item", nome="Sanduíche", preco=1500, ficha={str(pao): 1}, alergenicos="glúten")["id"]
        self.m1, self.m2 = (self.d("acesso", papel="mesa", nome=n)["chave"] for n in "12")
        self.coz, self.sal = (self.d("acesso", papel=p, nome="t1")["chave"] for p in ("cozinha", "salao"))

    def dono(self, rota, quem="DONO", **j):
        return self.c.post(f"/api/casa/dono/{rota}", json=j, headers={"X-Teste-Assinou": quem} if quem else {}).get_json()

    def d(self, acao, **j):
        r = self.dono(f"{self.casa}/{acao}", **j)
        assert r["ok"], r
        return r

    def cli(self, rota, mesa, visita=VA, j=None):
        f = self.c.get if j is None else self.c.post
        return f(f"/api/casa/cliente/{rota}", json=j, headers={"X-Casa-Mesa": mesa, "X-Casa-Visita": visita})

    def eq(self, rota, chave, j=None):
        f = self.c.get if j is None else self.c.post
        return f(f"/api/casa/equipe/{rota}", json=j, headers={"X-Casa-Equipe": chave})

    def pede(self, chave="pedido-01", mesa=None, visita=VA, q=1):
        return self.cli("pedir", mesa or self.m1, visita, {"chave": chave, "itens": [{"item": self.item, "qtd": q, "preco": 1}]})


@pytest.fixture
def m(tmp_path):
    return Mundo(tmp_path)


def test_do_qr_ao_pagamento(m):
    c = m.cli("cardapio", m.m1).get_json()
    assert c["mesa"] == "1" and c["moeda"] == "BRL" and c["itens"][0]["alergenicos"] == "glúten" and "custo" not in str(c)
    p = m.pede().get_json()["pedido"]
    assert p["total"] == 1500 and p["estado"] == "aguardando"
    assert m.pede().get_json()["pedido"]["id"] == p["id"]                          # toque repetido
    assert m.eq("painel", m.coz).get_json()["pedidos"] == []                       # cozinha só vê o que foi aceito
    assert m.eq("andar", m.sal, {"pedido": p["id"], "estado": "aceito"}).get_json()["ok"]
    coz = m.eq("painel", m.coz).get_json()
    assert coz["pedidos"][0]["itens"][0]["nome"] == "Sanduíche" and "total" not in str(coz) and "preco" not in str(coz)
    for ch, e in ((m.coz, "preparando"), (m.coz, "pronto"), (m.sal, "entregue")):
        assert m.eq("andar", ch, {"pedido": p["id"], "estado": e}).get_json()["ok"]
    assert m.cli("pedidos", m.m1).get_json()["pedidos"][0]["estado"] == "entregue"
    assert m.eq("conta", m.sal, {"mesa": "1", "total": 1500, "forma": "dinheiro"}).get_json()["ok"]
    assert m.eq("painel", m.sal).get_json()["contas"] == [] and m.d("resumo")["hoje"]["vendas"] == 1500
    assert not m.eq("conta", m.sal, {"mesa": "1", "total": 1500, "forma": "dinheiro"}).get_json()["ok"]     # não cobra duas vezes


def test_outro_aparelho_nao_ve_nem_mexe_no_pedido(m):
    p = m.pede().get_json()["pedido"]
    assert m.cli("pedidos", m.m1, VB).get_json()["pedidos"] == []
    assert not m.cli("desistir", m.m1, VB, {"pedido": p["id"]}).get_json()["ok"]
    assert not m.pede(visita=VB).get_json()["ok"]                                   # chave do pedido alheio não o abre
    assert m.cli("desistir", m.m1, VA, {"pedido": p["id"]}).get_json()["ok"]


def test_cada_chave_so_abre_a_sua_porta(m, tmp_path):
    p = m.pede().get_json()["pedido"]["id"]
    assert m.eq("painel", m.m1).status_code == 403 and m.cli("cardapio", m.sal).status_code == 404
    for e in ("aceito", "cancelado", "entregue"):
        assert m.eq("andar", m.coz, {"pedido": p, "estado": e}).status_code == 403
    assert m.eq("conta", m.coz, {"mesa": "1", "total": 1, "forma": "dinheiro"}).status_code == 403
    outra = m.dono("criar", quem="OUTRO", nome="Vizinho", moeda="JPY")["casa"]
    assert m.eq("painel", outra + "." + m.sal.split(".")[1]).status_code == 403
    for quem in (None, "OUTRO"):
        for a in ("negocio", "acesso", "item", "movimento", "resumo"):
            assert m.c.post(f"/api/casa/dono/{m.casa}/{a}", json={"papel": "salao", "nome": "x"},
                            headers={"X-Teste-Assinou": quem} if quem else {}).status_code == 403
    assert m.dono("criar", quem=None, nome="x", moeda="BRL")["ok"] is False


def test_trocar_o_qr_mata_o_antigo(m):
    novo = m.d("acesso", papel="mesa", nome="1")["chave"]
    assert m.cli("cardapio", m.m1).status_code == 404 and m.cli("cardapio", novo).status_code == 200
    assert m.casa not in open(m.bp.cartorio.pasta / f"{m.casa}.db", "rb").read().decode("latin1")
    assert novo.split(".")[1] not in open(m.bp.cartorio.pasta / f"{m.casa}.db", "rb").read().decode("latin1")   # só o resumo


def test_foto_do_qr_nao_trava_a_casa(m):
    r = [m.pede(f"pedido-{i:03}", visita=f"{i:040}", q=20).get_json()["ok"] for i in range(8)]
    c = m.bp.cartorio.abrir(m.casa)
    assert r.count(True) == 2 and c.saldo(1) == 10                                  # 50 pães: dois pedidos de 20
    assert m.pede("pedido-m2", mesa=m.m2, visita=VB, q=5).get_json()["ok"]          # a outra mesa continua
    x = c._abrir()
    x.execute("UPDATE pedido SET ts=ts-?", (K.ESPERA_ACEITE + 5,))
    x.close()
    m.eq("painel", m.sal)
    assert c.saldo(1) == 50 and {p["estado"] for p in m.cli("pedidos", m.m2, VB).get_json()["pedidos"]} == {"cancelado"}


def test_limite_de_espera_por_mesa(m):
    r = [m.pede(f"pedido-{i:03}", visita=f"{i:040}").get_json()["ok"] for i in range(7)]
    assert r == [True] * 5 + [False] * 2


def test_conta_que_mudou_nao_e_cobrada_errada(m):
    a = m.pede("pedido-a1").get_json()["pedido"]["id"]
    m.eq("andar", m.sal, {"pedido": a, "estado": "aceito"})
    b = m.pede("pedido-a2").get_json()["pedido"]["id"]
    assert "aceite" in m.eq("conta", m.sal, {"mesa": "1", "total": 1500, "forma": "cartao"}).get_json()["erro"]
    m.eq("andar", m.sal, {"pedido": b, "estado": "aceito"})
    assert "mudou" in m.eq("conta", m.sal, {"mesa": "1", "total": 1500, "forma": "cartao"}).get_json()["erro"]
    assert m.eq("conta", m.sal, {"mesa": "1", "total": 3000, "forma": "cartao"}).get_json()["pedidos"] == 2


@pytest.mark.parametrize("j", [[], "x", {"itens": 1}, {"itens": ["x"]}, {"chave": 5, "itens": [{}]}, {"chave": "pedido-xx", "itens": [{"item": []}]},
                               {"chave": "pedido-xx", "itens": [{"item": 1, "qtd": {}}]}, {"chave": "pedido-xx", "itens": [{"item": 10**30, "qtd": 1}]}])
def test_lixo_e_recusado_sem_quebrar(m, j):
    assert m.cli("pedir", m.m1, j=j).status_code == 400
    for r, k in (("desistir", {"pedido": j}), ("chamar", {"tipo": j})):
        assert m.cli(r, m.m1, j=k).status_code == 400
    for r, k in (("andar", {"pedido": j, "estado": "aceito"}), ("andar", {"pedido": 1, "estado": j}), ("conta", {"mesa": j, "total": j, "forma": j})):
        assert m.eq(r, m.sal, k).status_code in (400, 403)
    assert m.eq("atender", m.sal, {"chamado": j}).status_code in (200, 400)
    assert m.c.post(f"/api/casa/dono/{m.casa}/acesso", json={"papel": j, "nome": j}, headers={"X-Teste-Assinou": "DONO"}).status_code == 400


def test_fechada_nao_recebe_e_chamado_nao_acumula(m):
    for _ in range(5):
        assert m.cli("chamar", m.m1, j={"tipo": "conta"}).get_json()["ok"]
    assert len(m.eq("painel", m.sal).get_json()["chamados"]) == 1
    m.d("negocio", aberta="nao")
    assert "fechada" in m.pede().get_json()["erro"] and m.cli("cardapio", m.m1).get_json()["ok"]


def test_adivinhar_chave_e_freado(m):
    r = [m.cli("cardapio", f"{m.casa}.{i:024}").status_code for i in range(40)]
    assert r[0] == 404 and r[-1] == 429
    assert m.cli("cardapio", m.m1).status_code == 200                               # quem tem a chave certa não paga pelo vizinho
    for ruim in ("", ".", "../../x.y", m.casa, m.casa + ".", "x" * 5000):
        assert m.cli("cardapio", ruim).status_code in (404, 429)


def test_paginas_com_politica_e_sem_arquivo_alheio(m):
    r = m.c.get("/mesa")
    assert r.status_code == 200 and "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert m.c.get("/casa-web/../casa.py").status_code == 404 and m.c.get("/casa-web/casa.py").status_code == 404


def test_dono_cadastra_revenda_bipando_e_edita(m, monkeypatch):
    from core.estabelecimento import pesquisa
    pedidos = []
    monkeypatch.setattr(pesquisa, "procurar", lambda g, i: pedidos.append(g) or {"nome": "Suco", "confirmado": False})
    r = m.d("codigo", codigo="4006381333931")
    assert r["produto"] is None and r["rascunho"]["nome"] == "Suco"
    n = m.d("revenda", nome="Suco", preco=900, codigo="4006381333931", quantidade=12, custo=3600, alergenicos="")
    assert m.d("codigo", codigo="4006381333931")["produto"]["itens"][0]["id"] == n["item"] and len(pedidos) == 1    # conhecido não vai à internet
    assert m.d("receber", codigo="4006381333931", embalagens=3, custo=900)["saldo"] == 15
    antes = m.d("ver")
    for ruim in ({"nome": "Suco", "preco": 1}, {"nome": "Outro", "preco": 1, "codigo": "4006381333931"}, {"nome": "X", "preco": -1},
                 {"nome": "X", "preco": 1, "custo": 5}, {"nome": "X", "preco": 1, "codigo": "4006381333932"}, {"preco": 1}, {"nome": "X"}):
        assert not m.dono(f"{m.casa}/revenda", **ruim)["ok"]
    assert m.d("ver") == antes                                                       # recusado não deixa metade
    m.d("mudar_item", item=n["item"], preco=950, ativo=False)
    assert [i["id"] for i in m.cli("cardapio", m.m1).get_json()["itens"]] == [m.item]
    for ruim in ({"preco": "1"}, {"id": 9}, {"setor=0,preco": 1}, {"nome": ""}, {}, {"ativo": 1}):
        assert not m.dono(f"{m.casa}/mudar_item", item=n["item"], **ruim)["ok"]
    assert "chave" not in str(m.d("ver")["acessos"]) and "hash" not in str(m.d("ver")["acessos"])
    assert m.c.post(f"/api/casa/dono/{m.casa}/ver", json={}).status_code == 403


def test_mudar_a_receita_vale_para_o_proximo_pedido(m):
    c = m.bp.cartorio.abrir(m.casa)
    a = m.pede("pedido-r1").get_json()["pedido"]["id"]
    queijo = m.d("ingrediente", nome="Queijo", unidade="g")["id"]
    m.d("movimento", ingrediente=queijo, qtd=100, tipo="compra", custo=500)
    m.d("mudar_item", item=m.item, ficha={"1": 2, str(queijo): 30})
    assert m.d("ver")["itens"][0]["ficha"] == {"1": 2, str(queijo): 30}
    m.pede("pedido-r2")
    assert c.saldo(1) == 47 and c.saldo(queijo) == 70
    m.eq("andar", m.sal, {"pedido": a, "estado": "cancelado"})
    assert c.saldo(1) == 48                                                          # devolve o que saiu na época: 1, não 2
    for ruim in ({"1": 0}, {"1": "2"}, {"x": 1}, {"999": 1}, [1], {"1": -5}):
        assert not m.dono(f"{m.casa}/mudar_item", item=m.item, ficha=ruim)["ok"]
    assert m.d("ver")["itens"][0]["ficha"] == {"1": 2, str(queijo): 30}
    m.d("mudar_item", item=m.item, ficha={})
    assert m.d("ver")["itens"][0]["ficha"] == {}


def test_a_rede_nao_abre_casa_nova(tmp_path):
    app = Flask(__name__)
    app.register_blueprint(portas(tmp_path, lambda: "DONO", casas_novas=False))
    r = app.test_client().post("/api/casa/dono/criar", json={"nome": "X", "moeda": "BRL"})
    assert r.status_code == 403 and "própria loja" in r.get_json()["erro"]
    assert app.test_client().get("/api/casa/dono/minhas").get_json()["casas"] == []
