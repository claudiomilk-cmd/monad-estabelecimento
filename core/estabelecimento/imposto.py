# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Imposto sobre a venda (26/12/2026). Nenhum país está escrito na conta: a taxa é da loja, com data para começar.

  • modo "dentro": o preço do cardápio já inclui o imposto (Japão, Brasil); "fora": soma no fim da conta (EUA);
  • taxa em milésimos de 1% (8,875% = 8875), diferente para comer aqui e para levar;
  • cada taxa é uma lista [[dia em que começa, taxa], …]: a mudança anunciada entra sozinha no dia certo;
  • arredonda uma vez por taxa na conta inteira, não por prato.
Isto ajuda a conferir a conta; não é documento fiscal nem conselho de contador.
"""
from __future__ import annotations

import re
from datetime import date

LEVAR = ("retirada", "entrega")
ARREDONDAR = ("meio", "baixo", "cima")
INTEIRO = 100_000                          # 100% em milésimos de 1%

# Pontos de partida que o dono confere antes de salvar. Só entra aqui o que foi lido em fonte oficial, com a data da leitura.
SUGESTOES = {
    "JP": {"fonte": "https://www.nta.go.jp/taxes/shiraberu/zeimokubetsu/shohi/keigenzeiritsu/pdf/0026008-127_pamphlet.pdf",
           "conferido": "2026-12-26", "modo": "dentro", "arredondar": "baixo", "classes": [
               {"id": "comida", "aqui": [["", 10000]], "levar": [["", 8000], ["2027-04-01", 1000], ["2029-04-01", 8000]]},
               {"id": "alcool", "aqui": [["", 10000]], "levar": [["", 10000]]}]},
}


def _taxas(v) -> list[list]:
    if not isinstance(v, list) or not 1 <= len(v) <= 20:
        raise ValueError
    r = []
    for x in v:
        dia, t = x
        if not isinstance(dia, str) or isinstance(t, bool) or not isinstance(t, int) or not 0 <= t <= INTEIRO:
            raise ValueError
        if dia and date.fromisoformat(dia).isoformat() != dia:
            raise ValueError
        r.append([dia, t])
    if r[0][0] or [x[0] for x in r] != sorted({x[0] for x in r}):          # a 1ª vale desde sempre; as outras em ordem, sem repetir
        raise ValueError
    return r


def conferir(cfg) -> dict:
    """A configuração limpa, ou ValueError."""
    try:
        if cfg["modo"] not in ("dentro", "fora") or cfg.get("arredondar", "meio") not in ARREDONDAR or not 1 <= len(cfg["classes"]) <= 12:
            raise ValueError
        cl = []
        for c in cfg["classes"]:
            if not re.fullmatch(r"[a-z0-9_]{1,20}", c["id"]) or not isinstance(c.get("nome", ""), str):
                raise ValueError
            cl.append({"id": c["id"], "nome": c.get("nome", "").strip()[:40], "aqui": _taxas(c["aqui"]), "levar": _taxas(c["levar"])})
        if len({c["id"] for c in cl}) != len(cl):
            raise ValueError
        return {"modo": cfg["modo"], "arredondar": cfg.get("arredondar", "meio"), "classes": cl}
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ValueError("imposto") from None


def taxa(cfg: dict, classe: str, canal: str, dia: str) -> int:
    """A taxa daquele dia. Item sem classe usa a primeira da lista."""
    c = next((c for c in cfg["classes"] if c["id"] == classe), cfg["classes"][0])
    return [t for d, t in c["levar" if canal in LEVAR else "aqui"] if d <= dia][-1]


def _dividir(a: int, b: int, como: str) -> int:
    return a // b if como == "baixo" else -(-a // b) if como == "cima" else (2 * a + b) // (2 * b)


def partes(linhas) -> list[dict]:
    """linhas = (modo, arredondar, taxa, valor). Uma parte por taxa: valor somado e o imposto dele."""
    soma: dict[tuple, int] = {}
    for modo, como, t, valor in linhas:
        if modo and t is not None:
            soma[modo, como, t] = soma.get((modo, como, t), 0) + valor
    return [{"modo": m, "taxa": t, "sobre": v, "imposto": _dividir(v * t, INTEIRO + (t if m == "dentro" else 0), como)}
            for (m, como, t), v in sorted(soma.items())]


def por_fora(ps: list[dict]) -> int:
    return sum(p["imposto"] for p in ps if p["modo"] == "fora")
