# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Estações: cada aparelho faz só o que o dono deixou, e quem não é da loja não faz nada."""
import json
import secrets
import sqlite3
import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from core.estabelecimento import estacoes as E
from tests.test_estabelecimento_portas import Mundo


class Aparelho:
    def __init__(self, m, loja=None):
        self.m, self.loja, self.k, self.id = m, loja or m.casa, Ed25519PrivateKey.generate(), None
        self.pub = self.k.public_key().public_bytes_raw().hex()

    def entrar(self, convite, /, **troca):
        loja, codigo = convite.split(".")
        j = {"convite": E.id_do_convite(codigo), "pub": self.pub, "prova": E.prova(codigo, loja, self.pub),
             "assinatura": self.k.sign(E.texto_da_entrada(loja, self.pub)).hex(), **troca}
        r = self.m.c.post(f"/api/casa/estacao/{loja}/entrar", json=j)
        if r.get_json().get("ok"):
            self.id = r.get_json()["estacao"]
        return r

    def cab(self, acao, corpo, ts=None, nonce=None, loja=None):
        ts, nonce = ts or int(time.time()), nonce or secrets.token_urlsafe(18)
        a = self.k.sign(E.texto(loja or self.loja, "POST", f"/api/casa/estacao/{self.loja}/{acao}", corpo, ts, nonce)).hex()
        return {"X-Casa-Estacao": f"{self.id}.{ts}.{nonce}.{a}", "Content-Type": "application/json"}

    def faz(self, acao, **j):
        b = json.dumps(j).encode()
        return self.m.c.post(f"/api/casa/estacao/{self.loja}/{acao}", data=b, headers=self.cab(acao, b))


@pytest.fixture
def m(tmp_path):
    return Mundo(tmp_path)


def nova(m, nome="Balcão 1", funcao="balcao", pode=None):
    m.d("funcao", nome=funcao, pode=pode or E.MODELOS[funcao])
    a = Aparelho(m)
    assert a.entrar(m.d("convidar", nome=nome, funcao=funcao)["convite"]).status_code == 200
    return a


def test_balcao_vende_recebe_e_nao_ve_o_resto(m):
    a = nova(m)
    v = a.faz("ver").get_json()
    assert v["nome"] == "Balcão 1" and v["itens"][0]["preco"] == 1500 and v["mesas"] == ["1", "2"]
    assert not {"estoque", "acessos", "avisos"} & v.keys() and "ficha" not in v["itens"][0] and "custo" not in json.dumps(v)
    venda = {"chave": "balcao-0001", "canal": "balcao", "itens": [{"item": m.item, "qtd": 2, "preco": 1}]}
    r = a.faz("vender", **venda).get_json()
    assert r["pedido"]["estado"] == "aceito" and r["conta"]["total"] == 3000
    assert a.faz("vender", **venda).get_json()["pedido"]["id"] == r["pedido"]["id"]                 # fila reenviada não duplica
    (k,) = a.faz("painel").get_json()["balcao"]
    assert a.faz("pagar", pedido=k["pedido"], total=1, forma="dinheiro").status_code == 400
    assert a.faz("pagar", pedido=k["pedido"], total=3000, forma="dinheiro").get_json()["ok"]
    assert a.faz("pagar", pedido=k["pedido"], total=3000, forma="dinheiro").status_code == 400     # não recebe duas vezes
    assert a.faz("painel").get_json()["balcao"] == []


TODAS = {"painel": {}, "vender": {"chave": "x" * 9, "canal": "balcao", "itens": [{"item": 1}]}, "atender": {"chamado": 1}, "conta": {"mesa": "1", "total": 0, "forma": "outro"},
         "pagar": {"pedido": 1, "total": 0, "forma": "outro"}, "ingrediente": {"nome": "Sal", "unidade": "g"}, "item": {"nome": "Chá", "preco": 1},
         "revenda": {"nome": "Bala", "preco": 1}, "codigo": {"codigo": "4901234567894"}, "ligar_codigo": {"codigo": "4901234567894", "ingrediente": 1},
         "receber": {"codigo": "4901234567894", "embalagens": 1}, "resumo": {}, "andar:preparando": {"pedido": 1, "estado": "preparando"},
         "andar:cancelado": {"pedido": 1, "estado": "cancelado"}, "movimento:compra": {"ingrediente": 1, "qtd": 1, "tipo": "compra"},
         "movimento:perda": {"ingrediente": 1, "qtd": -1, "tipo": "perda"}, "movimento:ajuste": {"ingrediente": 1, "qtd": 1, "tipo": "ajuste", "motivo": "x"},
         "mudar_item:nome": {"item": 1, "nome": "Y"}, "mudar_item:preco": {"item": 1, "preco": 2}, "mudar_item:os_dois": {"item": 1, "nome": "Z", "preco": 3}}
LIBERA = {"vender": {"vender", "codigo"}, "pedidos": {"painel", "atender", "andar:preparando", "andar:cancelado"}, "preparar": {"painel", "andar:preparando"},
          "contas": {"painel", "conta", "pagar"}, "produtos": {"ingrediente", "item", "revenda", "codigo", "ligar_codigo", "mudar_item:nome"},
          "precos": {"mudar_item:preco"}, "estoque_ver": {"codigo"}, "entrada": {"codigo", "receber", "movimento:compra"},
          "perdas": {"movimento:perda", "movimento:ajuste"}, "resultado": {"resumo"}}
DO_DONO = ("negocio", "imposto", "acesso", "tirar_acesso", "estacoes", "funcao", "convidar", "revogar", "diario", "criar", "minhas", "inventada")


@pytest.mark.parametrize("p", E.PERMISSOES)
def test_cada_permissao_contra_cada_acao(m, monkeypatch, p):
    from core.estabelecimento import pesquisa
    monkeypatch.setattr(pesquisa, "procurar", lambda *a: None)
    a = nova(m, funcao="f", pode=[p])
    passou = {n for n, j in TODAS.items() if a.faz(n.split(":")[0], **j).status_code != 403}
    assert passou == LIBERA[p]
    for x in DO_DONO:
        assert a.faz(x, nome="Balcão 1", pode=list(E.PERMISSOES), aberta="nao").status_code == 403, x


def test_so_preparar_nao_ve_dinheiro(m):
    a = nova(m, "Fogão", "cozinha")
    m.pede()
    assert a.faz("painel").get_json()["pedidos"] == []
    m.eq("andar", m.sal, {"pedido": 1, "estado": "aceito"})
    t = a.faz("painel").get_json()
    assert len(t["pedidos"]) == 1 and "1500" not in json.dumps(t) and t["contas"] == t["balcao"] == []


def test_convite_vale_uma_vez_e_dez_minutos(m, monkeypatch):
    m.d("funcao", nome="balcao", pode=["vender"])
    v = m.d("convidar", nome="A", funcao="balcao")["convite"]
    assert Aparelho(m).entrar(v).status_code == 200 and Aparelho(m).entrar(v).status_code == 400
    v = m.d("convidar", nome="B", funcao="balcao")["convite"]
    agora = time.time()
    monkeypatch.setattr(E.time, "time", lambda: agora + E.CONVITE + 1)
    assert Aparelho(m).entrar(v).status_code == 400


def test_quem_escuta_a_rede_nao_aproveita_o_convite(m):
    m.d("funcao", nome="balcao", pode=["vender"])
    v = m.d("convidar", nome="A", funcao="balcao")["convite"]
    loja, codigo = v.split(".")
    bom, ladrao = Aparelho(m), Aparelho(m)
    visto = {"convite": E.id_do_convite(codigo), "prova": E.prova(codigo, loja, bom.pub)}
    assert ladrao.entrar(v, **visto).status_code == 400                                             # troca a chave: a prova não bate
    assert ladrao.entrar(v, **visto, pub=bom.pub).status_code == 400                                # usa a chave do outro: não sabe assinar
    assert bom.entrar(v).status_code == 200


def test_revogar_e_mudar_funcao_valem_no_proximo_toque(m):
    a = nova(m)
    m.d("funcao", nome="balcao", pode=["preparar"])
    assert a.faz("vender", **TODAS["vender"]).status_code == 403
    assert m.d("revogar", estacao=a.id)["ok"] and a.faz("ver").status_code == 401
    b = Aparelho(m)
    assert b.entrar(m.d("convidar", nome="Balcão 1", funcao="balcao")["convite"]).status_code == 200    # o nome volta a servir
    assert m.dono(f"{m.casa}/convidar", nome="Balcão 1", funcao="balcao")["ok"] is False


def test_assinatura_nao_se_repete_nem_serve_em_outro_lugar(m):
    a, b = nova(m), json.dumps({}).encode()
    rota = f"/api/casa/estacao/{m.casa}/"
    h = a.cab("ver", b)
    assert m.c.post(rota + "ver", data=b, headers=h).status_code == 200
    assert m.c.post(rota + "ver", data=b, headers=h).status_code == 401                             # copiada
    assert m.c.post(rota + "painel", data=b, headers=a.cab("ver", b)).status_code == 401            # outra ação
    assert m.c.post(rota + "ver", data=b'{"a":1}', headers=a.cab("ver", b)).status_code == 401      # outro corpo
    assert m.c.post(rota + "ver", data=b, headers=a.cab("ver", b, loja="z" * 12)).status_code == 401
    r = m.c.post(rota + "ver", data=b, headers=a.cab("ver", b, ts=int(time.time()) + 900))
    assert r.status_code == 401 and r.get_json()["relogio"]
    outra = m.dono("criar", nome="Outra", moeda="BRL")["casa"]
    a.loja = outra
    assert a.faz("ver").status_code == 401                                                          # estação de uma loja não entra em outra


def test_estranho_nao_organiza(m):
    for x in ("estacoes", "funcao", "convidar", "revogar", "diario"):
        assert not m.dono(f"{m.casa}/{x}", quem="OUTRO", nome="x", pode=["vender"])["ok"]
        assert not m.dono(f"{m.casa}/{x}", quem=None)["ok"]


@pytest.mark.parametrize("j", [{"nome": "x", "pode": []}, {"nome": "x", "pode": ["tudo"]}, {"nome": "", "pode": ["vender"]}, {"nome": "x", "pode": "vender"},
                               {"nome": 1, "pode": ["vender"]}, {"nome": "a\nb", "pode": ["vender"]}, {"nome": "x", "pode": [["vender"]]}])
def test_funcao_torta(m, j):
    assert not m.dono(f"{m.casa}/funcao", **j)["ok"]


@pytest.mark.parametrize("j", [{"canal": "garcom"}, {"canal": "garcom", "mesa": "99"}, {"canal": "balcao", "mesa": "1"}, {"canal": "mesa", "mesa": "1"},
                               {"canal": ["balcao"]}, {"canal": "balcao", "itens": "x"}, {"canal": "balcao", "itens": [1]}, {"canal": "balcao", "chave": None}])
def test_venda_torta(m, j):
    assert nova(m).faz("vender", **{"chave": "x" * 10, "itens": [{"item": m.item}], **j}).status_code == 400


def test_garcom_registra_na_mesa(m):
    a = nova(m, "Ana", "garcom")
    assert a.faz("vender", chave="g" * 9, canal="garcom", mesa="2", itens=[{"item": m.item}]).status_code == 200
    (k,) = a.faz("painel").get_json()["contas"]
    assert (k["mesa"], k["total"]) == ("2", 1500) and a.faz("conta", mesa="2", total=1500, forma="cartao").status_code == 200


def test_diario_diz_quem_foi_e_denuncia_mudanca(m, tmp_path):
    a = nova(m, "Estoque", "estoque")
    a.faz("movimento", ingrediente=1, qtd=5, tipo="compra", custo=100)
    a.faz("movimento", ingrediente=1, qtd=-5, tipo="perda")                                         # negado: não entra
    d = m.d("diario")
    assert d["inteiro"] and d["linhas"][0]["quem"] == "Estoque" and "qtd=5" in d["linhas"][0]["alvo"]
    casa = m.bp.cartorio.abrir(m.casa)
    assert casa._ler("SELECT quem FROM movimento ORDER BY id DESC LIMIT 1")[0]["quem"] == "Estoque"
    b = sqlite3.connect(casa.arquivo)
    with pytest.raises(sqlite3.IntegrityError):
        b.execute("DELETE FROM diario")
    b.rollback()
    b.execute("DROP TRIGGER dia_fixo")
    b.execute("UPDATE diario SET quem='Outro' WHERE n=2")
    b.commit()
    b.close()
    assert not m.d("diario")["inteiro"]


def test_dono_tambem_atende(m):
    r = m.d("vender", chave="dono-00001", canal="retirada", itens=[{"item": m.item}])
    assert m.d("painel")["balcao"][0]["pedido"] == r["pedido"]["id"]
