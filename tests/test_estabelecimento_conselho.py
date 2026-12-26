"""O assistente da loja: só conclui com prova, e as contas batem com as vendas."""
import time
from datetime import datetime, timedelta

import pytest

from core.estabelecimento import conselho as K
from core.estabelecimento.casa import Casa, Recusado

AGORA = datetime(2026, 12, 21, 3, 0).timestamp()               # segunda-feira, loja fechada


@pytest.fixture
def casa(tmp_path):
    c = Casa(tmp_path / "x.db")
    c.negocio(nome="Bar", moeda="BRL", idioma="pt", aberta="sim")
    return c


def vender(casa, itens, quando, chave):
    p = casa.pedir(chave, "balcao", [{"item": i, "qtd": 1} for i in itens], confirmado=True, ts=quando)
    for e in ("preparando", "pronto", "entregue"):
        casa.andar(p["id"], e, "x")


def movimento(casa, porco=4):
    """28 dias: terça vende metade; o pico é às 12 h."""
    pao, queijo = casa.ingrediente("Pão", "un"), casa.ingrediente("Queijo", "g")
    casa.movimentar(pao, 5000, "compra", "d", 5000 * 100)
    casa.movimentar(queijo, 10**6, "compra", "d", 10**6 * 2)
    xis = casa.item("Xis", 1000, {pao: 1, queijo: 100})        # custa 3,00: sobra 70%
    ruim = casa.item("Prejuízo", 1000, {pao: 1, queijo: 380})  # custa 8,60: sobra 14%
    cafe = casa.item("Café", 400)
    esquecido = casa.item("Esquecido", 500)
    with casa._mexer() as c:
        c.execute("UPDATE item SET criado=1 WHERE id=?", (esquecido,))
    casa.item("Novidade", 500)                                 # criado agora: ainda não teve chance de vender
    n = 0
    for d in range(1, 28):
        dia = datetime.fromtimestamp(AGORA) - timedelta(days=d)
        for k in range(porco if dia.weekday() == 1 else porco * 2):
            n += 1
            vender(casa, [xis, cafe] if k % 2 else [ruim if k % 4 == 0 else xis], dia.replace(hour=12 if k < 5 else 19).timestamp(), f"venda-{n:05}")
    return n


def test_conclusoes_com_a_prova(casa):
    n = movimento(casa)
    r = K.analisar(casa, AGORA)
    t = {x["tipo"]: x for x in r["achados"]}
    assert (r["pedidos"], r["dias"], r["aprendendo"]) == (n, 27, False) and r["canais"] == {"balcao": n}
    assert t["dia_fraco"]["dia"] == 1 and t["dia_fraco"]["vezes"] == 4 and 40 <= t["dia_fraco"]["pct"] <= 55
    assert t["hora_pico"]["hora"] == 12
    assert t["margem_baixa"] == {"tipo": "margem_baixa", "nome": "Prejuízo", "pct": 14, "vendidos": 50}
    assert t["campeao"]["nome"] == "Xis" and t["campeao"]["valor"] == t["campeao"]["vendidos"] * 700
    assert {t["juntos"]["nome"], t["juntos"]["outro"]} == {"Xis", "Café"}
    assert [x["nome"] for x in r["achados"] if x["tipo"] == "parado"] == ["Esquecido"]
    assert "perda_alta" not in t
    casa.movimentar(1, -400, "perda", "d", motivo="mofo")
    with casa._mexer() as c:                                   # o livro não muda; a perda é de agora, então olha até agora
        c.execute("UPDATE pedido SET ts=ts+?", (time.time() - AGORA,))
    t = {x["tipo"]: x for x in K.analisar(casa)["achados"]}
    assert t["perda_alta"]["nome"] == "Pão" and t["perda_alta"]["valor"] == 40000


def test_pouca_historia_nao_vira_conselho(casa):
    r = K.analisar(casa, AGORA)
    assert r["aprendendo"] and r["achados"] == [] and (r["faltam_dias"], r["faltam_pedidos"]) == (14, 30)
    x = casa.item("Xis", 1000)
    for k in range(40):
        vender(casa, [x], AGORA - 86400 * (1 + k % 3), f"venda-{k:05}")
    r = K.analisar(casa, AGORA)
    assert r["aprendendo"] and (r["faltam_dias"], r["faltam_pedidos"]) == (11, 0)


def test_entrevista_guia_e_para_de_sugerir_o_que_ja_foi_feito(casa):
    assert K.sugestoes(casa, K.respostas(casa)) == []
    r = K.respostas(casa, {"ramo": "restaurante", "atende": ["entrega", "salao"], "equipe": "poucos", "dor": ["desperdicio", "lucro"], "meta": "vender"})
    assert r["atende"] == ["salao", "entrega"] and K.respostas(casa) == r
    assert K.sugestoes(casa, r) == ["produtos_receita", "mesas_qr", "aparelhos", "ponte", "perdas"]
    i = casa.ingrediente("Arroz", "g")
    casa.item("Prato", 2000)
    assert K.sugestoes(casa, r) == ["onde_vende", "mesas_qr", "aparelhos", "ponte", "receitas", "perdas", "imposto"]
    casa.mudar_item(1, ficha={str(i): 100}, onde=["salao", "entrega"])
    casa.dar_acesso("mesa", "1")
    assert K.sugestoes(casa, r, funcoes=1, ponte=True) == ["perdas", "imposto"]
    m = K.respostas(casa, {"ramo": "mercado", "equipe": "sozinho"})
    assert K.sugestoes(casa, m) == ["produtos_bipando", "imposto"]


@pytest.mark.parametrize("ruim", [{"ramo": "banco"}, {"ramo": ["loja", "outro"]}, {"atende": [1]}, {"atende": []and None or [{}]}, {"meta": 3}])
def test_resposta_estranha_e_recusada(casa, ruim):
    with pytest.raises(Recusado):
        K.respostas(casa, ruim)
