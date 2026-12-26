"""A ponte entre o servidor da loja e o delivery da rede: nenhum pedido se perde, ninguém paga duas vezes, ninguém mexe no que é de outro."""
import json
import time

import pytest

pytest.importorskip("core.delivery")          # o lado da rede não vem no repositório do servidor da loja
from core.delivery import delivery_service as D  # noqa: E402
from core.delivery import ponte as N
from core.estabelecimento import entrega as E
from core.estabelecimento.casa import Casa, Recusado
from tests.test_delivery_dinheiro import C, L, X, Banco, b  # noqa: F401
from tests.test_delivery_dinheiro import E as ENT

LOJA = "abcdefghijkm"


class Loja:
    def __init__(self, tmp, banco):
        self.casa, self.b, self.cai, self.corpos = Casa(tmp / "loja.db"), banco, False, []
        self.casa.negocio(nome="Cantina", moeda="BRL", idioma="pt", aberta="sim")
        self.pao = self.casa.ingrediente("Pão", "un")
        self.casa.movimentar(self.pao, 5, "compra", "dono", 500)
        self.lanche = self.casa.item("Lanche", 2500, {self.pao: 1})
        self.casa.mudar_item(self.lanche, mnda=100000)
        self.p = E.Ponte(self.casa, LOJA, self._rede)

    def _rede(self, corpo, cab):
        self.corpos.append((corpo, cab))
        if self.cai:
            raise ConnectionError("sem rede")
        cod, r, _ = N.sincronizar(cab, corpo, self.b)
        return cod, json.loads(json.dumps(r))

    def ligar(self, wallet=L):
        x = self.p.preparar(wallet)
        r = N.ligar(wallet, x["pub"], x["prova"], x["casa"])
        assert r.get("ok"), r
        self.p.ligar(r["nome"])
        self.p.volta()

    def prod(self, item=None):
        return E.id_na_rede(L, LOJA, item or self.lanche)

    def saldo(self):
        return self.casa.saldo(self.pao)

    def local(self, pid):
        return self.casa.da_rede(pid)["estado"]

    def andar(self, pid, *estados):
        for e in estados:
            self.casa.andar(self.casa.da_rede(pid)["id"], e, "equipe", e == "cancelado")
        self.p.volta()


@pytest.fixture
def j(tmp_path, b):  # noqa: F811
    x = Loja(tmp_path, b)
    x.ligar()
    return x


def pedir(j, qtd=1, item=None, **k):
    r = D.pedido_criar(C, {"loja_id": "l1", "itens": [{"produto_id": j.prod(item), "qtd": qtd}], **k}, j.b)
    assert "erro" not in r, r
    return r["id"]


def rede(pid):
    return D._pedidos()[pid]["status"]


def test_do_pedido_ao_dinheiro(j):
    pid = pedir(j, 2, observacoes="sem cebola " * 40)
    assert j.b.garantia() == 25
    j.p.volta()
    j.p.volta()                                                # repetir não faz outro pedido
    q = j.casa.painel()["pedidos"]
    assert [(x["estado"], x["canal"], x["rede"]) for x in q] == [("aguardando", "entrega", 1)] and len(q[0]["itens"][0]["obs"]) == 440
    assert j.saldo() == 3 and rede(pid) == "pendente"
    j.andar(pid, "aceito")
    assert rede(pid) == "confirmado"
    assert j.casa.painel()["balcao"] == []                     # já está pago lá: não aparece para cobrar de novo
    with pytest.raises(Recusado):
        j.casa.pagar_pedido(j.casa.da_rede(pid)["id"], 5000, "dinheiro")
    j.andar(pid, "preparando", "pronto")
    assert rede(pid) == "pronto"
    assert "erro" not in D.pedido_aceitar_entregador(ENT, pid, j.b)
    j.andar(pid, "entregue")
    D.pedido_entregue(ENT, pid)
    D.pedido_confirmar_entrega(C, pid, j.b)
    j.p.volta()
    j.p.volta()
    assert j.b.garantia() == 0 and round(j.b.s[L], 4) == 19.8
    r = j.casa._ler("SELECT forma,total FROM conta")
    assert r == [{"forma": "mnda", "total": 5000}] and j.casa.resultado(0, time.time() + 1)["vendas"] == 5000


def test_loja_recusa_e_o_cliente_recebe_tudo_de_volta(j):
    pid = pedir(j)
    j.p.volta()
    j.andar(pid, "cancelado")
    assert (rede(pid), j.b.s[C], j.b.garantia(), j.saldo()) == ("cancelado", 100, 0, 4)     # equipe disse que já estava feito
    pid = pedir(j)
    j.casa.movimentar(j.pao, -4, "perda", "dono", motivo="caiu")
    j.p.volta()                                                # acabou antes de o pedido chegar
    assert (rede(pid), j.b.s[C], j.casa.da_rede(pid)) == ("cancelado", 100, None)
    assert D._prods()[j.prod()]["disponivel"] is False


def test_ninguem_aceitou_a_tempo(j):
    pid = pedir(j)
    j.p.volta()
    with j.casa._mexer() as c:
        c.execute("UPDATE pedido SET ts=ts-1300")
    j.p.volta()
    assert (j.local(pid), rede(pid), j.b.s[C], j.saldo()) == ("cancelado", "cancelado", 100, 5)


def test_cliente_cancela_em_cada_etapa(j):
    """Antes do aceite, sozinho. Depois, a loja é avisada uma vez e decide; se ela passa do prazo, o cliente cancela sozinho."""
    pid = pedir(j)
    j.p.volta()
    assert "erro" not in D.pedido_cancelar(C, pid, j.b)
    j.p.volta()
    assert (j.local(pid), j.saldo(), j.b.s[C]) == ("cancelado", 5, 100) and not j.casa.painel()["chamados"]
    for k, (etapas, estoque) in enumerate(((("aceito",), 5), (("aceito", "preparando"), 4), (("aceito", "preparando", "pronto"), 3))):
        pid = pedir(j)
        j.p.volta()
        j.andar(pid, *etapas)
        assert D.pedido_cancelar(C, pid, j.b)["quer_cancelar"]
        j.p.volta()
        j.p.volta()
        assert [x["tipo"] for x in j.casa.painel()["chamados"]] == ["quer_cancelar"] and j.local(pid) == etapas[-1]
        if k == 0:
            j.casa.andar(j.casa.da_rede(pid)["id"], "cancelado", "equipe")      # a loja concorda; nada foi feito ainda
        else:
            ps = D._pedidos()
            ps[pid]["ts_confirmado"] -= ps[pid]["tempo_estimado_min"] * 60 + 1
            D._save(D._PEDIDOS_F, ps)
            assert "erro" not in D.pedido_cancelar(C, pid, j.b)
        j.p.volta()
        j.p.volta()
        assert (j.local(pid), j.saldo()) == ("cancelado", estoque), etapas
        for x in j.casa.painel()["chamados"]:
            j.casa.atender(x["id"])
    assert j.b.s[C] == 100 and j.b.garantia() == 0


def test_dono_aceita_pelo_app_e_entregador_se_adianta(j):
    pid = pedir(j)
    j.p.volta()
    D.pedido_confirmar(L, pid)
    j.p.volta()
    assert j.local(pid) == "aceito"
    D.pedido_aceitar_entregador(ENT, pid, j.b)                 # pegou antes de ficar pronto: a cozinha continua vendo
    j.p.volta()
    assert j.local(pid) == "aceito"
    j.andar(pid, "preparando", "pronto")
    assert (j.local(pid), rede(pid)) == ("pronto", "a_caminho")


def test_queda_no_meio_nao_perde_nem_repete(j):
    pid = pedir(j)
    j.cai = True
    with pytest.raises(ConnectionError):
        j.p.volta()
    j.cai = False
    j.p.volta()
    j.casa.andar(j.casa.da_rede(pid)["id"], "aceito", "equipe")
    j.cai = True
    with pytest.raises(ConnectionError):
        j.p.volta()
    j.casa.andar(j.casa.da_rede(pid)["id"], "preparando", "equipe")
    j.casa.andar(j.casa.da_rede(pid)["id"], "pronto", "equipe")
    j.cai = False
    j.p.volta()                                                # duas etapas atrasadas de uma vez
    assert rede(pid) == "pronto" and len(j.casa.painel()["pedidos"]) == 1


def test_loja_sem_noticia_nao_recebe_pedido_pago(j, monkeypatch):
    agora = time.time()
    monkeypatch.setattr(N.time, "time", lambda: agora + N.SUMIU + 5)
    r = D.pedido_criar(C, {"loja_id": "l1", "itens": [{"produto_id": j.prod(), "qtd": 1}]}, j.b)
    assert "fechada" in r["erro"] and j.b.s[C] == 100
    monkeypatch.setattr("core.security.carteiras_classes.e_publica", lambda w: True)
    assert D.vitrine(list(D._lojas().values()))[0]["aberta"] is False
    monkeypatch.undo()
    

def test_so_aparece_o_que_o_lojista_escolheu(j):
    so_loja = j.casa.item("Café no balcão", 500)
    j.casa.mudar_item(so_loja, onde=["salao", "levar"], mnda=5000)
    so_entrega = j.casa.item("Caixa congelada", 9000)
    j.casa.mudar_item(so_entrega, onde=["entrega"], mnda=300000)
    sem_preco = j.casa.item("Sem preço na rede", 900)
    j.p.volta()
    na_rede = {p["nome"] for p in D.produtos_da_loja("l1")}
    assert na_rede == {"Bolo", "Lanche", "Caixa congelada"}
    assert {x["id"] for x in j.casa.cardapio()} == {j.lanche, so_loja, sem_preco}
    with pytest.raises(Recusado, match="não é vendido assim"):
        j.casa.pedir("chave-000001", "balcao", [{"item": so_entrega}], confirmado=True)
    with pytest.raises(Recusado, match="não é vendido assim"):
        j.casa.pedir("chave-000002", "entrega", [{"item": so_loja}], confirmado=True)
    j.casa.pedir("chave-000003", "retirada", [{"item": so_loja}], confirmado=True)
    j.casa.mudar_item(j.lanche, ativo=False)
    j.p.volta()
    assert {p["nome"] for p in D.produtos_da_loja("l1")} == {"Bolo", "Caixa congelada"}
    for ruim in ([], ["lua"], "salao", [1], None):
        with pytest.raises(Recusado):
            j.casa.mudar_item(j.lanche, onde=ruim)


def test_produto_posto_a_mao_fica_com_o_dono(j):
    D.pedido_criar(C, {"loja_id": "l1", "itens": [{"produto_id": "p1", "qtd": 1}]}, j.b)
    j.p.volta()
    assert j.casa.painel()["pedidos"] == [] and j.p.situacao()["fora"] == 1
    N.desligar(L)
    assert [p["nome"] for p in D.produtos_da_loja("l1")] == ["Bolo"]
    with pytest.raises(Recusado):
        j.p.volta()
    assert j.p.situacao()["ligada"] is False and j.p.volta() == {}


def test_nao_se_mexe_no_que_e_de_outro(j, tmp_path):
    pid = pedir(j)
    lojas = D._lojas()
    lojas["l2"] = {"id": "l2", "wallet": X, "nome": "Vizinha", "aberta": True}
    D._save(D._LOJAS_F, lojas)
    (tmp_path / "v").mkdir()
    v = Loja(tmp_path / "v", j.b)
    v.ligar(X)
    r = v.p._falar(casa=LOJA, aberta=True, marca="x", produtos=[{"id": j.prod(), "nome": "Falso", "preco": 1, "tem": True}],
                   acoes=[{"pedido": pid, "acao": a} for a in ("confirmar", "pronto", "cancelar", "roubar")])
    assert r["pedidos"] == [] and rede(pid) == "pendente" and D._prods()[j.prod()]["nome"] == "Lanche"
    assert D._lojas()["l1"]["aberta"] is True
    # repetir um pedido antigo, trocar o corpo, chave desconhecida, prova de outra carteira
    corpo, cab = j.corpos[-1]
    assert N.sincronizar(cab, corpo, j.b)[0] == 409
    assert N.sincronizar(cab, corpo + b" ", j.b)[0] == 400
    assert N.sincronizar("a" * 64 + cab[64:], corpo, j.b)[0] == 403
    for lixo in ("", "x", None, cab.replace(".", "-")):
        assert N.sincronizar(lixo, corpo, j.b)[0] == 400
    x = v.p.preparar(X)
    assert "erro" in N.ligar(L, x["pub"], x["prova"], LOJA)
    assert "erro" in N.ligar(L, [1], x["prova"], LOJA) and "erro" in N.ligar("MCPninguem", x["pub"], x["prova"], LOJA)


def test_o_endereco_do_cliente_nao_vai_para_a_loja(j):
    pedir(j, endereco_entrega="Rua Secreta 7", cliente_nick="Fulana")
    r = json.dumps(j.p.volta())
    assert "Secreta" not in r and "Fulana" not in r and C not in r


def test_lixo_da_rede_nao_derruba_a_loja(j):
    for p in ({}, {"id": 1, "status": "pendente"}, {"id": "z", "status": "pendente", "itens": [{"produto_id": j.prod(), "qtd": "9"}]},
              {"id": "y", "status": "pendente", "itens": [{"produto_id": j.prod(), "qtd": -1}]}, {"id": "w", "status": "outra coisa"}):
        j.p._acertar([p], L)
    assert j.casa.painel()["pedidos"] == [] and j.saldo() == 5


def test_endereco_da_rede_so_com_assinatura(monkeypatch):
    import base64

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    k, falsa = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    monkeypatch.setattr(E, "CHAVES", {"k1": k.public_key().public_bytes_raw().hex()})
    monkeypatch.delenv("MONAD_REDE", raising=False)

    def aviso(url, ts, com=k, app="MONAD"):
        p = json.dumps({"app": app, "url": url, "ts": ts})
        return json.dumps({"event": "message", "message": json.dumps({"k": "k1", "p": p, "s": base64.b64encode(com.sign(p.encode())).decode()})})
    t = "\n".join((aviso("https://boa.example/", 20), aviso("https://velha.example", 10), aviso("https://falsa.example", 99, falsa),
                   aviso("http://aberta.example", 50), aviso("https://x.example", 60, app="OUTRO"), "lixo", "{}", '{"message": 3}'))
    assert E.achar_rede(lambda u: type("R", (), {"text": t})) == "https://boa.example"
    assert E.achar_rede(lambda u: type("R", (), {"text": ""})) is None


def test_mesma_senha_de_ontem_nao_esconde_o_cancelamento_de_hoje(b, tmp_path):
    """A senha recomeça a cada dia. O aviso da senha 1 de ontem (menos de 24 h) não pode calar o da senha 1 de hoje (26/12/2026)."""
    casa = Casa(tmp_path / "x.db")
    pao = casa.ingrediente("Pão", "un")
    casa.movimentar(pao, 50, "compra", "dono", 500)
    i = casa.item("Lanche", 2500, {pao: 1})
    agora = time.time()
    with casa._mexer() as c:
        for n, (dia, ts) in enumerate([("2026-12-25", agora - 3600 * 20), ("2026-12-26", agora - 60)]):
            c.execute("INSERT INTO pedido(chave,dia,senha,canal,mesa,total,custo,sem_ficha,estado,ts,rede) VALUES(?,?,1,'rede','',2500,0,0,'aceito',?,?)",
                      (f"k{n}", dia, ts, f"r{n}"))
        c.execute("INSERT INTO chamado(mesa,tipo,ts,atendido) VALUES('1','quer_cancelar',?,?)", (agora - 3600 * 19, agora - 3600 * 18))
    for _ in range(2):                                     # repetir a volta não repete o aviso
        casa.rede_mudou("r1", "confirmado", True)
    assert [x["tipo"] for x in casa.painel()["chamados"]] == ["quer_cancelar"]
    assert i
