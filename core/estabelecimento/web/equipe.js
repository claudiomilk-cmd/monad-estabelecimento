// SPDX-License-Identifier: AGPL-3.0-or-later
"use strict";
if (location.hash.length > 1) { guarda("casa_equipe", location.hash.slice(1)); history.replaceState(null, "", location.pathname); }   // a chave some da barra de endereço
const CAB = { "X-Casa-Equipe": guarda("casa_equipe") || "", get "X-Casa-Idioma"() { return lg; } };
const T = {
  pt: ["Esperando aceite", "Na fila", "Preparando", "Pronto", "Aceitar", "Começar", "Pronto", "Entregue", "Cozinha", "Salão", "Caixa", "Mesa", "Pedido", "min", "Cancelar", "Não fazer a comida", "Já foi feita (perda)", "Voltar", "pediu a conta", "chamou", "Atendi", "Pedidos", "Nenhum pedido agora", "Contas abertas", "Recebi o pagamento", "Dinheiro", "Cartão", "Outro", "Sem conexão: nada mudou. Tente de novo.", "Sem conexão: a lista pode estar atrasada", "Este aparelho não tem acesso. Peça um QR novo ao dono.", "Não deu certo: confira a lista e tente de novo.", "Imposto", "incluído", "o pedido foi cancelado na entrega", "o cliente quer cancelar"],
  en: ["Waiting for approval", "In line", "Preparing", "Ready", "Accept", "Start", "Ready", "Delivered", "Kitchen", "Dining room", "Cashier", "Table", "Order", "min", "Cancel", "Do not make it", "Already made (loss)", "Back", "asked for the bill", "called", "Done", "Orders", "No orders right now", "Open bills", "Payment received", "Cash", "Card", "Other", "No connection: nothing changed. Try again.", "No connection: this list may be out of date", "This device has no access. Ask the owner for a new QR code.", "It did not work: check the list and try again.", "Tax", "included", "the delivery order was cancelled", "the customer wants to cancel"],
  es: ["Esperando aceptación", "En cola", "Preparando", "Listo", "Aceptar", "Empezar", "Listo", "Entregado", "Cocina", "Salón", "Caja", "Mesa", "Pedido", "min", "Cancelar", "No hacer la comida", "Ya se hizo (pérdida)", "Volver", "pidió la cuenta", "llamó", "Atendido", "Pedidos", "Ningún pedido ahora", "Cuentas abiertas", "Pago recibido", "Efectivo", "Tarjeta", "Otro", "Sin conexión: nada cambió. Inténtalo de nuevo.", "Sin conexión: la lista puede estar atrasada", "Este aparato no tiene acceso. Pide un QR nuevo al dueño.", "No funcionó: revisa la lista e inténtalo de nuevo.", "Impuesto", "incluido", "el pedido a domicilio fue cancelado", "el cliente quiere cancelar"],
  fr: ["En attente d'acceptation", "En file", "En préparation", "Prêt", "Accepter", "Commencer", "Prêt", "Servi", "Cuisine", "Salle", "Caisse", "Table", "Commande", "min", "Annuler", "Ne pas préparer", "Déjà préparé (perte)", "Retour", "demande l'addition", "appelle", "C'est fait", "Commandes", "Aucune commande pour l'instant", "Additions ouvertes", "Paiement reçu", "Espèces", "Carte", "Autre", "Pas de connexion : rien n'a changé. Réessayez.", "Pas de connexion : la liste peut être en retard", "Cet appareil n'a pas accès. Demandez un nouveau QR au propriétaire.", "Échec : vérifiez la liste et réessayez.", "Taxe", "comprise", "la commande en livraison a été annulée", "le client veut annuler"],
  ja: ["承認待ち", "順番待ち", "調理中", "完成", "受ける", "調理開始", "完成", "提供済み", "厨房", "ホール", "レジ", "テーブル", "注文", "分", "取り消す", "作らない", "もう作った（ロス）", "戻る", "お会計の依頼", "呼び出し", "対応した", "注文", "今は注文がありません", "未会計", "支払いを受け取った", "現金", "カード", "その他", "接続できず、変更されていません。もう一度お試しください。", "接続できません。一覧が古い可能性があります", "この端末は使えません。オーナーに新しいQRを依頼してください。", "できませんでした。一覧を確認してもう一度お試しください。", "消費税", "内税", "配達の注文が取り消されました", "お客様がキャンセルを希望しています"],
};
const lg = T[(navigator.language || "en").slice(0, 2)] ? navigator.language.slice(0, 2) : "en", t = (i) => T[lg][i];
document.documentElement.lang = lg;
const ORDEM = ["aguardando", "aceito", "preparando", "pronto", "entregue"], PAPEIS = ["cozinha", "salao", "caixa"];
let d = null, visto = "", confirma = null;
async function agir(c, corpo) { const r = await pedirAoServidor("equipe/" + c, CAB, corpo); confirma = null; if (!r.ok) aviso(!r.cod ? t(28) : EXPLICA.includes(lg) && r.erro ? r.erro : t(31)); visto = ""; await atualiza(); }
const pergunta = (k) => { confirma = k; desenha(); };
function cartao(p) {
  const min = Math.max(0, Math.floor((d.agora - p.ts) / 60)), e = ORDEM.indexOf(p.estado), prox = ORDEM[e + 1], rotulo = t(4 + e), coz = d.papel === "cozinha", k = "p" + p.id;
  const pode = !coz || prox === "preparando" || prox === "pronto";
  const botoes = confirma === k
    ? [el("button", { textContent: t(15), onclick: () => agir("andar", { pedido: p.id, estado: "cancelado" }) }), p.estado === "preparando" ? el("button", { textContent: t(16), onclick: () => agir("andar", { pedido: p.id, estado: "cancelado", usado: true }) }) : null, el("button", { textContent: t(17), onclick: () => pergunta(null) })]
    : [pode ? el("button", { className: "p", textContent: rotulo, onclick: () => agir("andar", { pedido: p.id, estado: prox }) }) : null, !coz && p.estado !== "pronto" ? el("button", { textContent: t(14), onclick: () => pergunta(k) }) : null];
  return el("div", { className: "cx" }, el("div", { className: "li" }, el("div", { className: "gd", textContent: p.mesa ? t(11) + " " + p.mesa : t(12) }), el("span", { className: min >= 15 ? "er" : "s", textContent: min + " " + t(13) })),
    el("p", { className: p.estado === "aguardando" ? "av" : "s", textContent: t(12) + " " + p.senha + " · " + t(e) }),
    ...p.itens.map((i) => el("div", {}, el("p", {}, el("b", { textContent: i.qtd + "× " + i.nome })), i.obs ? el("p", { className: "av", textContent: "⚠ " + i.obs }) : null)), el("div", { className: "bt" }, ...botoes));
}
function desenha() {
  if (!d) return;
  const din = (v) => dinheiro(v, d.moeda, navigator.language);
  id("casa").textContent = d.casa; id("papel").textContent = t(8 + PAPEIS.indexOf(d.papel));
  id("chamados").replaceChildren(...d.chamados.map((c) => el("div", { className: "cx li" }, el("div", { className: "gd", textContent: ["cancelado", "quer_cancelar"].includes(c.tipo) ? t(12) + " " + c.mesa + ": " + t(c.tipo === "cancelado" ? 34 : 35) : t(11) + " " + c.mesa + ": " + (c.tipo === "conta" ? t(18) : t(19)) }), el("button", { className: "p", textContent: t(20), onclick: () => agir("atender", { chamado: c.id }) }))));
  id("pedidos").replaceChildren(el("h2", { textContent: d.pedidos.length ? t(21) : t(22) }), el("div", { className: "gr" }, ...d.pedidos.map(cartao)));
  id("contas").replaceChildren(...(d.contas.length ? [el("h2", { textContent: t(23) }), el("div", { className: "gr" }, ...d.contas.map((c) => el("div", { className: "cx" }, el("div", { className: "li" }, el("div", { className: "gd", textContent: t(11) + " " + c.mesa }), el("b", { textContent: din(c.total) })),
    ...(c.impostos || []).map((p) => el("p", { className: "s", textContent: t(32) + " " + taxa(p.taxa, lg) + (p.modo === "dentro" ? " (" + t(33) + ")" : "") + ": " + din(p.imposto) })),
    el("div", { className: "bt" }, ...(confirma === "c" + c.mesa ? [["dinheiro", t(25)], ["cartao", t(26)], ["outro", t(27)]].map(([f, n]) => el("button", { textContent: n, onclick: () => agir("conta", { mesa: c.mesa, total: c.total, forma: f }) })).concat(el("button", { textContent: t(17), onclick: () => pergunta(null) })) : [el("button", { textContent: t(24), onclick: () => pergunta("c" + c.mesa) })])))))] : []));
}
async function atualiza() {
  const r = await pedirAoServidor("equipe/painel", CAB);
  if (r.cod === 403) { d = null; id("rede").textContent = t(30); for (const x of ["chamados", "pedidos", "contas"]) id(x).replaceChildren(); return; }
  id("rede").textContent = r.ok ? "" : t(29);
  if (!r.ok) return;
  d = r; const agora = JSON.stringify([r.pedidos, r.contas, r.chamados, Math.floor(r.agora / 60)]);
  if (agora !== visto) { visto = agora; desenha(); }
}
setInterval(() => { if (!document.hidden) atualiza(); }, 4000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) atualiza(); });
atualiza();
