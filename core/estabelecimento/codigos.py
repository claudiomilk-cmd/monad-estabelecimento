# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Códigos de barras: ler, conferir e entender (26/12/2026). Código próprio, sem depender de serviço de fora.

Entra o texto que o leitor USB/Bluetooth "digita" ou que a câmera leu. Entende EAN-8, EAN-13, UPC-A, GTIN-14 (caixa) e GS1-128/DataMatrix, que
também traz validade, lote, quantidade e peso. Dígito verificador errado = recusado: melhor ler de novo que cadastrar o produto errado.
"""
from __future__ import annotations

import calendar
import re
from datetime import date

GS = "\x1d"                                                # separador dos campos de tamanho variável
_FIXOS = {"00": 18, "01": 14, "02": 14, "11": 6, "13": 6, "15": 6, "17": 6, "20": 2}
_VARIAVEIS = {"10": 20, "21": 20, "30": 8, "37": 8}


def digito(corpo: str) -> int:
    """Dígito verificador GS1: pesos 3 e 1 a partir da direita."""
    return -sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(corpo))) % 10


def gtin(texto: str) -> str | None:
    """Código comercial em 14 dígitos (assim EAN-13 e UPC-A do mesmo produto ficam iguais) ou None."""
    t = re.sub(r"[\s-]", "", texto or "")
    if not re.fullmatch(r"[0-9]{8}|[0-9]{12,14}", t) or not int(t) or digito(t[:-1]) != int(t[-1]):
        return None
    return t.zfill(14)


def _data(v: str, hoje: date) -> str | None:
    if not re.fullmatch(r"[0-9]{6}", v):
        return None
    a, m, d = int(v[:2]), int(v[2:4]), int(v[4:])
    seculo = hoje.year // 100 * 100
    dif = a - hoje.year % 100
    ano = seculo + a + (-100 if dif >= 51 else 100 if dif <= -50 else 0)      # regra do padrão GS1
    if not 1 <= m <= 12:
        return None
    ultimo = calendar.monthrange(ano, m)[1]
    if d > ultimo:
        return None
    return date(ano, m, d or ultimo).isoformat()             # dia 00 = fim do mês


def ler(texto: str, hoje: date | None = None) -> dict | None:
    """{"gtin", "validade", "lote", "quantidade", "peso_g", "interno"} só com o que o código traz; None se não der para confiar."""
    if not isinstance(texto, str) or not 8 <= len(texto) <= 200:
        return None
    hoje = hoje or date.today()
    t = re.sub(r"^\][A-Za-z][0-9]", "", texto.strip(" \r\n\t"))         # prefixo que alguns leitores mandam (]C1, ]d2)
    g = gtin(t)
    if g:
        if len(re.sub(r"[\s-]", "", t)) == 13 and g[1] == "2":
            return {"interno": g[1:]}                        # 20–29: etiqueta da própria loja/balança, não identifica o produto fora dela
        return {"gtin": g}
    if re.match(r"\([0-9]{2,4}\)", t):                      # forma impressa: (01)0789…(17)…
        partes = re.findall(r"\(([0-9]{2,4})\)([^(]*)", t)
        t = "".join(ai + v.strip() + ("" if ai in _FIXOS or ai.startswith("310") else GS) for ai, v in partes)
    t = t.lstrip(GS)
    r: dict = {}
    while t:
        ai = t[:2]
        if ai in _FIXOS:
            v, t = t[2:2 + _FIXOS[ai]], t[2 + _FIXOS[ai]:]
            if len(v) < _FIXOS[ai]:
                return None
            if ai in ("01", "02"):
                if not gtin(v):
                    return None
                r["gtin"] = v
            elif ai in ("15", "17"):
                d = _data(v, hoje)
                if not d:
                    return None
                r["validade"] = min(d, r.get("validade", d))
        elif re.match(r"310[0-5][0-9]{6}", t):
            r["peso_g"] = round(int(t[4:10]) * 1000 / 10 ** int(t[3]))
            t = t[10:]
        elif ai in _VARIAVEIS:
            v, _, t = t[2:].partition(GS)
            if not 1 <= len(v) <= _VARIAVEIS[ai]:
                return None
            if ai == "10":
                r["lote"] = v
            elif ai in ("30", "37"):
                if not v.isdigit():
                    return None
                r["quantidade"] = int(v)
        else:
            return None                                      # campo desconhecido: não adivinha o resto
        t = t.lstrip(GS)
    return r if "gtin" in r else None
