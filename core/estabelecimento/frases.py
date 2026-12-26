# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""As recusas nascem em português no código; aqui viram inglês e japonês. Idioma sem tradução recebe inglês."""
from __future__ import annotations

import re

_T = {
    "a casa está fechada": ("we are closed right now", "ただいま営業時間外です"),
    "aparelho não identificado": ("device not recognized", "端末を確認できません"),
    "entre": ("please sign in", "ログインしてください"),
    "entre com a sua carteira": ("please sign in with your wallet", "ウォレットでログインしてください"),
    "este aparelho não pode fazer isso": ("this device is not allowed to do that", "この端末ではその操作はできません"),
    "este aparelho não tem acesso": ("this device has no access", "この端末は使えません"),
    "este aparelho não está ligado a esta loja": ("this device is not connected to this shop", "この端末はこの店舗に接続されていません"),
    "este QR não vale mais: peça ajuda à equipe": ("this QR code is no longer valid: please ask the staff", "このQRコードは無効です。スタッフにお尋ねください"),
    "ficha inválida": ("invalid recipe", "レシピが正しくありません"),
    "receita inválida": ("invalid recipe", "レシピが正しくありません"),
    "já existe ou não combina com o que está cadastrado": ("it already exists or does not match what is registered", "すでに登録されているか、登録内容と一致しません"),
    "muitas tentativas": ("too many attempts: wait a moment", "試行回数が多すぎます。少し待ってください"),
    "muitos pedidos seguidos nesta mesa": ("too many orders in a row from this table", "このテーブルからの注文が続きすぎています"),
    "muitos toques: espere um pouco": ("too many taps: wait a moment", "操作が多すぎます。少し待ってください"),
    "não consegui ler esse código — tente de novo": ("could not read that code: try again", "コードを読み取れませんでした。もう一度お試しください"),
    "não existe": ("not found", "見つかりません"),
    "os dados agora ficam no servidor da própria loja: atualize o app": ("data now stays on the shop's own server: please update the app", "データはお店のサーバーに保存されるようになりました。アプリを更新してください"),
    "pedido inválido": ("invalid order", "注文内容が正しくありません"),
    "só o dono da casa": ("only the owner can do this", "オーナーのみ操作できます"),
    "a casa já aceitou: chame alguém da equipe": ("already accepted: please call the staff", "すでに受け付けています。スタッフをお呼びください"),
    "acesso inválido": ("invalid access", "アクセス設定が正しくありません"),
    "a conta mudou: confira de novo": ("the bill has changed: check it again", "会計が変わりました。もう一度確認してください"),
    "a embalagem está cadastrada diferente nas duas lojas": ("the package is registered differently in the two shops", "2店舗で商品の入数の登録が異なります"),
    "ajuste precisa de motivo": ("an adjustment needs a reason", "調整には理由が必要です"),
    "cadastre o produto nas duas lojas antes": ("register the product in both shops first", "先に両方の店舗で商品を登録してください"),
    "chamado inválido": ("invalid call", "呼び出しが正しくありません"),
    "custo sem quantidade": ("cost without a quantity", "数量のない仕入額です"),
    "dado do negócio inválido": ("invalid business detail", "店舗情報が正しくありません"),
    "envio não encontrado": ("shipment not found", "出荷が見つかりません"),
    "esse código já é de outro produto ou tem outra quantidade": ("that code belongs to another product or has another quantity", "このコードは別の商品か、別の数量で登録されています"),
    "esse código já está cadastrado": ("that code is already registered", "このコードは登録済みです"),
    "esse número de envio já foi usado": ("that shipment number was already used", "この出荷番号は使用済みです"),
    "esta mesa já tem pedidos esperando: chame alguém da equipe": ("this table already has orders waiting: please call the staff", "このテーブルには確認待ちの注文があります。スタッフをお呼びください"),
    "falta o nome ou o código não foi lido": ("the name is missing or the code was not read", "名前がないか、コードを読み取れていません"),
    "faltou mercadoria: diga o motivo": ("goods are missing: give the reason", "不足があります。理由を入力してください"),
    "filial não encontrada": ("branch not found", "支店が見つかりません"),
    "forma de pagamento inválida": ("invalid payment method", "支払い方法が正しくありません"),
    "há pedido esperando aceite nesta mesa": ("an order at this table is still waiting for approval", "このテーブルに承認待ちの注文があります"),
    "nome inválido": ("invalid name", "名前が正しくありません"),
    "permissão inválida": ("invalid permission", "権限の設定が正しくありません"),
    "função não encontrada": ("role not found", "役割が見つかりません"),
    "já existe uma estação com esse nome": ("a station with that name already exists", "同じ名前の端末がすでにあります"),
    "convite inválido ou vencido: peça outro ao dono": ("invalid or expired invitation: ask the owner for another", "招待が無効か期限切れです。オーナーに新しい招待を依頼してください"),
    "mesa não encontrada": ("table not found", "テーブルが見つかりません"),
    "gorjeta inválida": ("invalid tip", "チップの設定が正しくありません"),
    "recibo não encontrado": ("receipt not found", "領収書が見つかりません"),
    "ponte recusada": ("the delivery connection was turned off", "配達の接続は停止されています"),
    "imposto inválido": ("invalid tax settings", "税率の設定が正しくありません"),
    "ingrediente inválido": ("invalid ingredient", "材料が正しくありません"),
    "item não encontrado": ("item not found", "商品が見つかりません"),
    "item sem nome": ("the item needs a name", "商品名を入力してください"),
    "já existe um produto com esse nome": ("a product with that name already exists", "同じ名前の商品がすでにあります"),
    "limite de casas por carteira": ("limit of shops reached", "登録できる店舗数の上限です"),
    "movimento inválido": ("invalid stock entry", "在庫の記録が正しくありません"),
    "nada para mudar": ("nothing to change", "変更はありません"),
    "não há tudo isso no estoque": ("there is not that much in stock", "在庫が足りません"),
    "o pedido precisa ter de 1 a 60 itens": ("the order must have 1 to 60 items", "注文は1～60点にしてください"),
    "pedido grande demais: chame alguém da equipe": ("the order is too large: please call the staff", "注文が多すぎます。スタッフをお呼びください"),
    "pedido não encontrado": ("order not found", "注文が見つかりません"),
    "produto não cadastrado nesta loja": ("product not registered in this shop", "この店舗に登録されていない商品です"),
    "produto novo: cadastre antes de dar entrada": ("new product: register it before receiving stock", "新しい商品です。入荷の前に登録してください"),
    "quantidade ou custo não combina com o tipo": ("the quantity or cost does not match the entry type", "数量または仕入額が記録の種類と合いません"),
    "transferência inválida": ("invalid transfer", "移動の内容が正しくありません"),
    "um dos itens não está mais no cardápio": ("one of the items is no longer on the menu", "メニューから外れた商品が含まれています"),
}
_GERAL = ("that did not work: check the details and try again", "できませんでした。内容を確認してもう一度お試しください")


def dizer(frase: str, idioma: str) -> str:
    i = (idioma or "en").strip().lower()[:2]
    if i == "pt":
        return frase
    k = 1 if i == "ja" else 0
    if frase in _T:
        return _T[frase][k]
    m = re.fullmatch(r"acabou: (.+)", frase, re.S)
    if m:
        return (f"sold out: {m[1]}", f"売り切れ：{m[1]}")[k]
    m = re.fullmatch(r"não é vendido assim: (.+)", frase, re.S)
    if m:
        return (f"not sold this way: {m[1]}", f"この方法では販売していません：{m[1]}")[k]
    return _GERAL[k]
