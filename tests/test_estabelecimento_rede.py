# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from core.estabelecimento.casa import Casa, Recusado
from core.estabelecimento.rede import Rede

COD = "4006381333931"


def loja(tmp, nome, regiao, qtd=0, custo=0, ts=None):
    c = Casa(tmp / f"{nome}.db")
    i = c.ingrediente("Suco de uva", "un")
    c.ligar_codigo(COD, i)
    c.item("Suco de uva", 500, {i: 1})
    if qtd:
        c.movimentar(i, qtd, "compra", "dono", custo=custo, ts=ts)
    return {"casa": c, "regiao": regiao}


def total(r):
    return sum(x["saldo"] for x in r.onde_tem(COD)) + sum(e["embalagens"] for e in r.a_caminho())


def test_transferencia_nao_cria_nem_perde(tmp_path):
    r = Rede({"a": loja(tmp_path, "a", "sul", 100, 20000), "b": loja(tmp_path, "b", "norte")})
    n = r.enviar("a", "b", COD, 10, "ana", chave="envio-0001")
    assert r.enviar("a", "b", COD, 10, "ana", chave="envio-0001") == n       # toque repetido
    assert [x["saldo"] for x in r.onde_tem(COD)] == [90, 0] and total(r) == 100
    assert r.chegou("a", n, 10, "bia") == {"entrou": 10, "falta": 0, "repetido": False}
    assert r.chegou("a", n, 10, "bia")["repetido"] and total(r) == 100 and not r.a_caminho()
    b = r.filiais["b"]["casa"]
    p = b.pedir("pedido-0001", "balcao", [{"item": 1, "qtd": 1}], confirmado=True)
    assert b._ler("SELECT custo FROM pedido WHERE id=?", p["id"])[0]["custo"] == 200     # o custo viaja junto


def test_falta_na_chegada_exige_motivo_e_aparece(tmp_path):
    r = Rede({"a": loja(tmp_path, "a", "sul", 10), "b": loja(tmp_path, "b", "sul")})
    n = r.enviar("a", "b", COD, 10, "ana")
    with pytest.raises(Recusado):
        r.chegou("a", n, 9, "bia")
    with pytest.raises(Recusado):
        r.chegou("a", n, 11, "bia", "veio a mais")
    assert r.chegou("a", n, 9, "bia", "uma quebrou")["falta"] == 1
    assert r.filiais["b"]["casa"]._ler("SELECT falta,motivo FROM chegada")[0] == {"falta": 1, "motivo": "uma quebrou"}


def test_muitos_ao_mesmo_tempo(tmp_path):
    r = Rede({"a": loja(tmp_path, "a", "sul", 30), "b": loja(tmp_path, "b", "sul")})

    def um(i):
        try:
            return r.enviar("a", "b", COD, 1, "ana", chave=f"envio-{i % 40:04}")
        except Recusado:
            return None
    with ThreadPoolExecutor(8) as ex:
        feitos = {x for x in ex.map(um, range(80)) if x}
    assert len(feitos) == 30 and total(r) == 30
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda n: r.chegou("a", n, 1, "bia"), list(feitos) * 2))
    assert sorted(x["saldo"] for x in r.onde_tem(COD)) == [0, 30] and total(r) == 30


def test_loja_sem_contato_nao_vira_zero(tmp_path):
    r = Rede({"a": loja(tmp_path, "a", "sul", 5), "b": loja(tmp_path, "b", "sul", 9)})
    r.filiais["b"]["casa"].arquivo = str(tmp_path / "nao" / "existe.db")
    assert {x["filial"]: x["saldo"] for x in r.onde_tem(COD)} == {"a": 5, "b": None}


def test_embalagem_diferente_e_recusada(tmp_path):
    r = Rede({"a": loja(tmp_path, "a", "sul", 5), "b": {"casa": Casa(tmp_path / "b.db"), "regiao": "sul"}})
    with pytest.raises(Recusado):
        r.enviar("a", "b", COD, 1, "ana")
    b = r.filiais["b"]["casa"]
    b.ligar_codigo(COD, b.ingrediente("Suco", "un"), fator=6)
    with pytest.raises(Recusado):
        r.enviar("a", "b", COD, 1, "ana")
    assert total(r) == 5


def test_regiao_compara_por_loja_e_por_dia_com_estoque(tmp_path):
    """Sul: 3 lojas vendendo 2 por dia. Norte: 1 loja vendendo 5 por dia, mas o produto acabou no 3º dia."""
    fim = time.time()
    ini = fim - 10 * 86400
    f = {f"s{k}": loja(tmp_path, f"s{k}", "sul", 100, ts=ini - 99) for k in range(3)}
    f["n"] = loja(tmp_path, "n", "norte", 15, ts=ini - 99)
    f["o"] = loja(tmp_path, "o", "oeste")
    for nome, x in f.items():
        for d in range(10):
            q = 2 if nome[0] == "s" else 5 if nome == "n" and d < 3 else 0
            if q:
                x["casa"].pedir(f"pedido-{nome}-{d:03}", "balcao", [{"item": 1, "qtd": q}], confirmado=True, ts=ini + d * 86400 + 3600)
    r = Rede(f).por_regiao(COD, ini, fim)
    assert [x["regiao"] for x in r] == ["norte", "sul", "oeste"]
    assert r[0]["por_loja_dia"] == 5 and r[0]["dias_sem"] == 7 and r[0]["vendidos"] == 15
    assert r[1]["por_loja_dia"] == 2 and r[1]["vendidos"] == 60 and r[2]["por_loja_dia"] is None
