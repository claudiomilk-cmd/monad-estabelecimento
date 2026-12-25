# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
from datetime import date

import pytest

from core.estabelecimento import codigos as C, pesquisa as P

H = date(2026, 12, 26)


def test_mesmo_produto_em_formatos_diferentes():
    assert C.ler("036000291452") == C.ler("0036000291452") == {"gtin": "00036000291452"}
    assert C.ler("96385074") == {"gtin": "00000096385074"}
    assert C.ler(" 4006381333931\r\n") == {"gtin": "04006381333931"}     # leitor USB manda Enter no fim


@pytest.mark.parametrize("x", ["4006381333932", "123", "", None, "0000000000000", "abc12345678", "9" * 500, "٤٠٠٦٣٨١٣٣٣٩٣١"])
def test_leitura_errada_e_recusada(x):
    assert C.ler(x) is None


def test_todo_digito_trocado_e_pego():
    bom = "4006381333931"
    for i in range(13):
        for d in "0123456789":
            if d != bom[i]:
                assert C.gtin(bom[:i] + d + bom[i + 1:]) is None


def test_gs1_com_validade_lote_quantidade_e_peso():
    e = {"gtin": "04006381333931", "validade": "2027-02-28", "lote": "AB12", "quantidade": 24}
    assert C.ler("(01)04006381333931(17)270200(10)AB12(37)24", H) == e
    assert C.ler(f"]C1010400638133393117270200" f"10AB12{C.GS}3724", H) == e
    assert C.ler("0104006381333931" "3103001250", H) == {"gtin": "04006381333931", "peso_g": 1250}


@pytest.mark.parametrize("x", ["(01)04006381333932(17)270200", "(01)04006381333931(17)271301", "(01)04006381333931(17)270230", "(17)270101",
                               "(01)04006381333931(99)xx"])
def test_gs1_duvidoso_e_recusado(x):
    assert C.ler(x, H) is None


def test_etiqueta_da_balanca_nao_vira_produto():
    corpo = "212345001250"
    assert C.ler(corpo + str(C.digito(corpo))) == {"interno": corpo + str(C.digito(corpo))}


class R:
    status_code = 200

    def __init__(self, d):
        self.d = d

    def json(self):
        return self.d


def test_pesquisa_limpa_e_so_manda_o_codigo():
    urls = []

    def pedir(u):
        urls.append(u)
        return R({"product": {"code": "4006381333931", "product_name": "<b>Caneta</b>\n\u202eazul " + "x" * 500, "brands": 7,
                              "allergens_tags": ["en:milk", 3]}})
    r = P.procurar("04006381333931", pedir=pedir)
    assert r["nome"].startswith("Caneta azul") and len(r["nome"]) <= 120 and "<" not in r["nome"] and r["marca"] == ""
    assert r["alergenicos_informados"] == ["milk"] and r["confirmado"] is False and r["credito"]
    assert len(urls) == 1 and "4006381333931.json" in urls[0]


def test_resposta_de_outro_produto_nao_serve():
    assert P.procurar("04006381333931", pedir=lambda u: R({"product": {"code": "111", "product_name": "Outro"}})) is None
    assert P.procurar("04006381333931", pedir=lambda u: R([])) is None
    assert P.procurar("../../x") is None
