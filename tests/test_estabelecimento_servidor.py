# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""O servidor da própria loja: quem é o dono, cópia de segurança que volta, e as recusas em outros idiomas."""
import json
import re
import sqlite3
import time
from pathlib import Path

import pytest

from core.estabelecimento import frases, servidor as S

BASE = Path(S.__file__).parent


class Loja:
    def __init__(self, pasta):
        self.pasta, self.cfg = pasta, S.Config(pasta)
        self.chave = self.cfg.d["chave"]
        self.app = S.criar_app(pasta, self.chave)
        self.c, self.n = self.app.test_client(), 0

    def cab(self, metodo, rota, corpo=b"", chave=None, ts=None, nonce=None):
        self.n += 1
        ts, nonce = ts or int(time.time()), nonce or f"nonce-{self.n:016d}"
        return {"X-Casa-Dono": f"{ts}.{nonce}.{S.assinar(chave or self.chave, metodo, rota, corpo, ts, nonce)}", "Content-Type": "application/json"}

    def post(self, acao, _cab=None, **j):
        rota, corpo = f"/api/casa/dono/{acao}", json.dumps(j).encode()
        return self.c.post(rota, data=corpo, headers=_cab or self.cab("POST", rota, corpo))

    def minhas(self, **k):
        r = "/api/casa/dono/minhas"
        return self.c.get(r, headers=self.cab("GET", r, **k))


@pytest.fixture
def l(tmp_path):
    return Loja(tmp_path / "loja")


def test_o_dono_entra_e_a_loja_funciona(l):
    i = l.post("criar", nome="食堂", moeda="JPY", idioma="ja").get_json()["casa"]
    assert [c["id"] for c in l.minhas().get_json()["casas"]] == [i]
    m = l.post(f"{i}/acesso", papel="mesa", nome="1").get_json()["chave"]
    r = l.c.get("/api/casa/cliente/cardapio", headers={"X-Casa-Mesa": m, "X-Casa-Visita": "v" * 30})
    assert r.get_json()["moeda"] == "JPY" and r.headers["Cache-Control"] == "no-store"
    assert l.c.get("/mesa").status_code == 200


def test_sem_a_chave_ninguem_entra(l):
    r = "/api/casa/dono/minhas"
    assert l.c.get(r).status_code == 401
    assert l.minhas(chave="outra").status_code == 401
    for ruim in ("", "x", "1.2.3", f"{int(time.time())}.{'a' * 20}.{'0' * 64}"):
        assert l.c.get(r, headers={"X-Casa-Dono": ruim}).status_code == 401
    # a chave crua no cabeçalho também não serve
    assert l.c.get(r, headers={"X-Casa-Dono": l.chave}).status_code == 401


def test_pedido_copiado_da_rede_nao_vale_outra_vez(l):
    r = "/api/casa/dono/minhas"
    h = l.cab("GET", r)
    assert l.c.get(r, headers=h).status_code == 200
    assert l.c.get(r, headers=h).status_code == 401


def test_assinatura_vale_so_para_aquele_pedido(l):
    corpo = json.dumps({"nome": "A", "moeda": "BRL"}).encode()
    h = l.cab("POST", "/api/casa/dono/criar", corpo)
    assert l.c.post("/api/casa/dono/criar", data=corpo.replace(b"BRL", b"USD"), headers=h).status_code == 401
    assert l.c.post("/api/casa/dono/criar?x=1", data=corpo, headers=h).status_code == 401
    assert l.c.post("/api/casa/dono/criar", data=corpo, headers=h).status_code == 200


def test_relogio_errado_avisa_e_nao_abre(l):
    for ts in (int(time.time()) - 3600, int(time.time()) + 3600):
        r = l.minhas(ts=ts)
        assert r.status_code == 401 and r.get_json()["relogio"] and abs(r.get_json()["agora"] - time.time()) < 5
    assert not l.minhas(chave="outra", ts=1700000000).get_json()["relogio"]          # sem a chave, nem isso fica sabendo


def test_depois_de_ligar_de_novo_pedido_velho_nao_vale(l):
    r = "/api/casa/dono/minhas"
    h = l.cab("GET", r, ts=int(time.time()) - 60)
    assert S.criar_app(l.pasta, l.chave).test_client().get(r, headers=h).status_code == 401


def test_tentativas_erradas_tem_freio(l):
    cod = [l.minhas(chave="outra").status_code for _ in range(70)]
    assert cod[0] == 401 and cod[-1] == 429
    assert l.minhas().status_code == 200                                              # o dono, no mesmo Wi-Fi, continua entrando


def test_chave_guardada_e_trocada(l):
    if S.os.name == "posix":
        assert (l.pasta / "servidor.json").stat().st_mode & 0o077 == 0
    assert S.Config(l.pasta).d["chave"] == l.chave and len(l.chave) >= 40
    c = S.Config(l.pasta)
    c.nova_chave()
    assert S.Config(l.pasta).d["chave"] != l.chave
    (l.pasta / "servidor.json").write_text("{estragado")
    with pytest.raises(ValueError):
        S.Config(l.pasta)                                                             # não inventa outra chave calado


def test_copia_volta_e_o_de_agora_nao_se_perde(l):
    i = l.post("criar", nome="Bodega", moeda="USD").get_json()["casa"]
    m = l.post(f"{i}/acesso", papel="mesa", nome="1").get_json()["chave"]
    copia = S.copiar(l.pasta)
    l.post(f"{i}/negocio", nome="Mudou")
    antes = S.restaurar(l.pasta, copia)
    n = Loja(l.pasta)
    assert n.minhas().get_json()["casas"][0]["nome"] == "Bodega"
    assert n.c.get("/api/casa/cliente/cardapio", headers={"X-Casa-Mesa": m, "X-Casa-Visita": "v" * 30}).status_code == 200    # QR impresso segue valendo
    assert sqlite3.connect(antes / f"{i}.db").execute("SELECT valor FROM negocio WHERE chave='nome'").fetchone()[0] == "Mudou"


def test_copia_estragada_nao_entra(l, tmp_path):
    l.post("criar", nome="Bodega", moeda="USD")
    copia = S.copiar(l.pasta)
    a = next(x for x in copia.glob("*.db") if x.name != "indice.db")
    a.write_bytes(b"lixo" * 5000)
    for ruim in (copia, tmp_path):
        with pytest.raises(RuntimeError):
            S.restaurar(l.pasta, ruim)
    assert Loja(l.pasta).minhas().get_json()["casas"][0]["nome"] == "Bodega"


def test_copias_velhas_saem_e_pasta_alheia_fica(l, tmp_path):
    d = tmp_path / "pendrive"
    (d / "fotos-da-familia").mkdir(parents=True)
    for k in range(S.GUARDAR + 3):
        S.copiar(l.pasta, d, 1_800_000_000 + k * 86400)
    assert len([x for x in d.iterdir() if x.name.startswith("20")]) == S.GUARDAR and (d / "fotos-da-familia").is_dir()


def test_toda_recusa_tem_ingles_e_japones():
    faltam = []
    for arq in BASE.glob("*.py"):
        for f in re.findall(r'(?:Recusado|nao|fala)\("([^"]+)"', arq.read_text(encoding="utf-8")):
            if f not in frases._T:
                faltam.append(f)
    assert not faltam
    for en, ja in frases._T.values():
        assert en.isascii() and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", ja)


def test_recusa_no_idioma_de_quem_pede(l):
    h = {"X-Casa-Mesa": "x.y", "X-Casa-Visita": "v" * 30}
    def erro(**k):
        return l.c.get("/api/casa/cliente/cardapio", headers={**h, **k}).get_json()["erro"]
    assert erro(**{"X-Casa-Idioma": "pt"}).startswith("este QR") and "ask the staff" in erro(**{"X-Casa-Idioma": "en"})
    assert "スタッフ" in erro(**{"Accept-Language": "ja-JP,ja;q=0.9"}) and "ask the staff" in erro(**{"Accept-Language": "de"})
    assert frases.dizer("acabou: Pão", "ja") == "売り切れ：Pão" and frases.dizer("frase nova", "en") == frases._GERAL[0]


def test_pagina_do_qr_fica_so_neste_computador(l):
    for idioma, titulo in (("pt_BR.UTF-8", "Ligue o seu celular"), ("ja_JP", "スマートフォン"), ("de_DE", "Connect your phone")):
        a = S.pagina_do_qr(l.pasta, l.cfg.parear("http://192.0.2.5:8717"), "http://192.0.2.5:8717", idioma)
        t = a.read_text(encoding="utf-8")
        assert titulo in t and "<svg" in t and "<?xml" not in t and l.chave not in t
        assert "<script" not in t and 'src="' not in t
    if S.os.name == "posix":
        assert a.stat().st_mode & 0o077 == 0
    assert l.c.get("/ligar.html").status_code == 404


def test_restaurar_que_falha_no_meio_deixa_como_estava(l, monkeypatch):
    l.post("criar", nome="Bodega", moeda="USD")
    copia, mover = S.copiar(l.pasta), S._mover
    monkeypatch.setattr(S, "_mover", lambda de, para: (_ for _ in ()).throw(OSError("preso")) if de.name == "casas.chegando" else mover(de, para))
    with pytest.raises(OSError):
        S.restaurar(l.pasta, copia)
    assert Loja(l.pasta).minhas().get_json()["casas"][0]["nome"] == "Bodega"


def test_abrir_junto_com_o_computador(l, tmp_path):
    casa = tmp_path / "Loja do José $100% `x`"
    d = S.iniciar_junto(casa, True, tmp_path / "a" / "monad-loja.desktop")
    t = d.read_text(encoding="utf-8")
    assert "José" in t and "100%%" in t and "Terminal=false" in t
    w = S.iniciar_junto(casa, True, tmp_path / "a" / "monad-loja.cmd").read_bytes().decode()
    assert "chcp 65001" in w and 'start "MONAD Loja" /min "' in w and "100%%" in w and w.endswith("\r\n")
    S.iniciar_junto(casa, False, d)
    S.iniciar_junto(casa, False, d)                                                    # desligar duas vezes não é erro
    assert not d.exists()
    if S.os.name == "posix":
        with pytest.raises(RuntimeError):
            S.iniciar_junto(tmp_path / 'com"aspas', True, d)
