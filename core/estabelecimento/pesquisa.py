# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""Pesquisa de produto na internet pelo código de barras (26/12/2026). O resultado é um RASCUNHO: só entra no cadastro depois do sim do comerciante.

Só o código sai daqui: nunca a loja, a carteira, o preço ou a foto. O que volta é dado de estranhos: limpo, cortado e nunca tratado como ordem.
Fonte: Open Food Facts (e irmãs para beleza e produtos gerais), base aberta e colaborativa. Exige dar o crédito (ODbL; fotos CC BY-SA) e pode ter erro.
"""
from __future__ import annotations

import re
import unicodedata

import requests

FONTES = {"alimento": "https://world.openfoodfacts.org", "beleza": "https://world.openbeautyfacts.org",
          "geral": "https://world.openproductsfacts.org"}
CAMPOS = "code,product_name,product_name_pt,product_name_en,product_name_ja,brands,quantity,ingredients_text,allergens_tags,categories_tags"
_s = requests.Session()
_s.trust_env = False
_s.headers["User-Agent"] = "product-lookup/1.0"


def limpar(v, maximo: int = 120) -> str:
    """Texto de estranho → texto simples de uma linha."""
    if not isinstance(v, str):
        return ""
    v = re.sub(r"<[^>]*>", " ", v)
    v = "".join(c if unicodedata.category(c)[0] != "C" else " " for c in v)
    return re.sub(r"\s+", " ", v).strip()[:maximo]


def _rascunho(p: dict, idioma: str, fonte: str) -> dict | None:
    nome = limpar(p.get(f"product_name_{idioma}")) or limpar(p.get("product_name"))
    if not nome:
        return None
    lista = lambda k: [limpar(x.split(":")[-1], 40) for x in (p.get(k) or [])[:12] if isinstance(x, str)]  # noqa: E731
    return {"nome": nome, "marca": limpar(p.get("brands"), 60), "conteudo": limpar(p.get("quantity"), 30),
            "ingredientes": limpar(p.get("ingredients_text"), 1500), "alergenicos_informados": lista("allergens_tags"),
            "categorias": lista("categories_tags"), "fonte": fonte, "credito": "Open Food Facts (ODbL)", "confirmado": False}


def procurar(gtin14: str, idioma: str = "pt", pedir=None) -> dict | None:
    """Rascunho do produto, ou None quando ninguém conhece o código (o comerciante completa à mão ou por foto)."""
    if not re.fullmatch(r"[0-9]{14}", gtin14) or not re.fullmatch(r"[a-z]{2}", idioma):
        return None
    cod = gtin14.lstrip("0").zfill(13) if len(gtin14.lstrip("0")) > 8 else gtin14[-8:]
    pedir = pedir or (lambda u: _s.get(u, timeout=8))
    for nome, base in FONTES.items():
        try:
            r = pedir(f"{base}/api/v2/product/{cod}.json?fields={CAMPOS},product_name_{idioma}")
            d = r.json() if r.status_code == 200 else {}
            p = d.get("product") if isinstance(d, dict) else None
            # a resposta tem de ser do código pedido
            if isinstance(p, dict) and str(p.get("code", "")).lstrip("0") == cod.lstrip("0"):
                x = _rascunho(p, idioma, nome)
                if x:
                    return x
        except (requests.RequestException, ValueError):
            continue
    return None
