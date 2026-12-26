// SPDX-License-Identifier: AGPL-3.0-or-later
"use strict";
const T = {
  pt: { mesa: "Mesa", carregando: "Abrindo o cardápio…", semqr: "Aponte a câmera para o QR da mesa.", sem: "Sem conexão. Tentando de novo…", fechada: "A casa está fechada agora. Dá para ver o cardápio, mas não pedir.",
    acabou: "Acabou", alerg: "Contém: ", nalerg: "Alergênicos não informados: pergunte à equipe.", salerg: "A casa informa: não contém alergênicos.", naodeu: "Não deu certo. Chame a equipe.", recado: "Recado (ex.: sem cebola)", pedir: "Pedir", chamar: "Chamar a equipe", conta: "Pedir a conta",
    chamou: "Avisamos a equipe.", enviado: "Pedido enviado. A equipe vai confirmar.", meus: "Seus pedidos", senha: "Pedido", desistir: "Desistir", total: "Total dos seus pedidos", menos: "Tirar um", mais: "Pôr mais um", vazio: "O cardápio ainda está vazio.",
    imposto: "Imposto", dentro: "imposto incluído", fora: "+ imposto", revise: "Confira e envie", voltar: "Voltar", enviar: "Enviar pedido", pago: "pago", repete: "Não sabemos se chegou. Toque de novo: não vai duplicar.",
    aguardando: "Esperando a equipe confirmar", aceito: "Confirmado", preparando: "Sendo preparado", pronto: "Pronto!", entregue: "Entregue", cancelado: "Cancelado" },
  en: { mesa: "Table", carregando: "Opening the menu…", semqr: "Point your camera at the table's QR code.", sem: "No connection. Trying again…", fechada: "We are closed right now. You can see the menu but not order.",
    acabou: "Sold out", alerg: "Contains: ", nalerg: "Allergens not provided: please ask the staff.", salerg: "The restaurant states: contains no allergens.", naodeu: "That did not work. Please ask the staff.", recado: "Note (e.g. no onions)", pedir: "Order", chamar: "Call staff", conta: "Ask for the bill",
    chamou: "We told the staff.", enviado: "Order sent. The staff will confirm it.", meus: "Your orders", senha: "Order", desistir: "Cancel", total: "Total of your orders", menos: "Remove one", mais: "Add one", vazio: "The menu is still empty.",
    imposto: "Tax", dentro: "tax included", fora: "+ tax", revise: "Check and send", voltar: "Back", enviar: "Send order", pago: "paid", repete: "We are not sure it arrived. Tap again: it will not be duplicated.",
    aguardando: "Waiting for the staff to confirm", aceito: "Confirmed", preparando: "Being prepared", pronto: "Ready!", entregue: "Delivered", cancelado: "Cancelled" },
  es: { mesa: "Mesa", carregando: "Abriendo la carta…", semqr: "Apunta la cámara al QR de la mesa.", sem: "Sin conexión. Intentando de nuevo…", fechada: "Ahora estamos cerrados. Puedes ver la carta, pero no pedir.",
    acabou: "Agotado", alerg: "Contiene: ", nalerg: "Alérgenos no informados: pregunta al personal.", salerg: "El local informa: no contiene alérgenos.", naodeu: "No se pudo. Pregunta al personal.", recado: "Nota (ej.: sin cebolla)", pedir: "Pedir", chamar: "Llamar al personal", conta: "Pedir la cuenta",
    chamou: "Avisamos al personal.", enviado: "Pedido enviado. El personal lo confirmará.", meus: "Tus pedidos", senha: "Pedido", desistir: "Cancelar", total: "Total de tus pedidos", menos: "Quitar uno", mais: "Añadir uno", vazio: "La carta todavía está vacía.",
    imposto: "Impuesto", dentro: "impuesto incluido", fora: "+ impuesto", revise: "Revisa y envía", voltar: "Volver", enviar: "Enviar pedido", pago: "pagado", repete: "No sabemos si llegó. Toca otra vez: no se duplicará.",
    aguardando: "Esperando la confirmación del personal", aceito: "Confirmado", preparando: "En preparación", pronto: "¡Listo!", entregue: "Entregado", cancelado: "Cancelado" },
  fr: { mesa: "Table", carregando: "Ouverture du menu…", semqr: "Visez le QR code de la table avec l'appareil photo.", sem: "Pas de connexion. Nouvel essai…", fechada: "Nous sommes fermés. Vous pouvez voir le menu, mais pas commander.",
    acabou: "Épuisé", alerg: "Contient : ", nalerg: "Allergènes non renseignés : demandez au personnel.", salerg: "L'établissement indique : sans allergènes.", naodeu: "Cela n'a pas fonctionné. Demandez au personnel.", recado: "Remarque (ex. : sans oignon)", pedir: "Commander", chamar: "Appeler le personnel", conta: "Demander l'addition",
    chamou: "Le personnel est prévenu.", enviado: "Commande envoyée. Le personnel va la confirmer.", meus: "Vos commandes", senha: "Commande", desistir: "Annuler", total: "Total de vos commandes", menos: "En retirer un", mais: "En ajouter un", vazio: "Le menu est encore vide.",
    imposto: "Taxe", dentro: "taxe comprise", fora: "+ taxe", revise: "Vérifiez et envoyez", voltar: "Retour", enviar: "Envoyer la commande", pago: "payé", repete: "Nous ne savons pas si elle est arrivée. Touchez encore : pas de doublon.",
    aguardando: "En attente de confirmation", aceito: "Confirmée", preparando: "En préparation", pronto: "Prête !", entregue: "Servie", cancelado: "Annulée" },
  ja: { mesa: "テーブル", carregando: "メニューを開いています…", semqr: "テーブルのQRコードをカメラで読み取ってください。", sem: "接続できません。再接続しています…", fechada: "ただいま営業時間外です。メニューは見られますが、注文はできません。",
    acabou: "売り切れ", alerg: "含まれるもの：", nalerg: "アレルギー情報は未登録です。スタッフにお尋ねください。", salerg: "お店の表示：アレルゲンを含みません。", naodeu: "うまくいきませんでした。スタッフにお声がけください。", recado: "ご要望（例：玉ねぎ抜き）", pedir: "注文", chamar: "スタッフを呼ぶ", conta: "お会計",
    chamou: "スタッフに知らせました。", enviado: "注文を送りました。スタッフが確認します。", meus: "ご注文", senha: "注文番号", desistir: "取り消す", total: "ご注文の合計", menos: "1つ減らす", mais: "1つ増やす", vazio: "メニューはまだありません。",
    imposto: "消費税", dentro: "税込", fora: "+ 税", revise: "確認して送信", voltar: "戻る", enviar: "注文を送る", pago: "支払い済み", repete: "届いたか確認できません。もう一度押しても二重にはなりません。",
    aguardando: "スタッフの確認待ち", aceito: "確認済み", preparando: "調理中", pronto: "できました！", entregue: "お渡し済み", cancelado: "取り消し" },
};
const NOMES = { pt: "Português", en: "English", es: "Español", fr: "Français", ja: "日本語" };
let lg = guarda("casa_idioma") || (navigator.language || "en").slice(0, 2);
if (!T[lg]) lg = "en";
const mesa = location.hash.slice(1);
const visita = guarda("casa_visita") || (guarda("casa_visita", sorteio()), guarda("casa_visita"));
const CAB = { "X-Casa-Mesa": mesa, "X-Casa-Visita": visita, get "X-Casa-Idioma"() { return lg; } };
let dados = null, pedidos = [], conta = null, revisando = false, ocupado = false, falhou = false;
let carrinho = {}, chave = null;
try { const g = JSON.parse(guarda("casa_carrinho:" + mesa) || "{}"); carrinho = g.c || {}; chave = g.k || null; } catch (e) { /* começa vazio */ }
const t = (k) => T[lg][k];
const motivo = (r) => (!r.cod || r.cod >= 500 ? t("sem") : EXPLICA.includes(lg) && r.erro ? r.erro : t("naodeu"));
const preco = (v) => dinheiro(v, dados.moeda, lg);
const marca = () => (dados.imposto ? " " + t(dados.imposto) : "");           // toda soma diz se o imposto está dentro ou por fora
const salva = () => guarda("casa_carrinho:" + mesa, JSON.stringify({ c: carrinho, k: chave }));
function muda(i, n) { const q = Math.min(20, Math.max(0, ((carrinho[i] || {}).qtd || 0) + n)); if (q) carrinho[i] = { ...(carrinho[i] || {}), qtd: q }; else delete carrinho[i]; chave = null; if (!Object.keys(carrinho).length) revisando = false; salva(); desenha(); }

function contador(i) {
  const q = (carrinho[i.id] || {}).qtd || 0;
  return el("div", { className: "n" }, q ? el("button", { textContent: "−", onclick: () => muda(i.id, -1), "aria-label": t("menos") + ": " + i.nome }) : null,
    q ? el("b", { textContent: q }) : null, el("button", { textContent: "+", className: q ? "" : "p", disabled: !dados.aberta, onclick: () => muda(i.id, 1), "aria-label": t("mais") + ": " + i.nome }));
}
function desenhaMenu() {
  const m = id("menu"); m.replaceChildren(); let cat = null;
  if (!dados.itens.length) m.append(el("p", { className: "s", textContent: t("vazio") }));
  for (const i of dados.itens) {
    if (i.categoria !== cat) { cat = i.categoria; if (cat) m.append(el("h2", { textContent: cat })); }
    const al = i.alergenicos === null ? t("nalerg") : i.alergenicos ? t("alerg") + i.alergenicos : t("salerg");
    m.append(el("div", { className: "cx li" }, el("div", {}, el("h3", { textContent: i.nome }), i.descricao ? el("p", { className: "s", textContent: i.descricao }) : null,
      el("p", { className: "s" + (i.alergenicos === "" ? "" : " av"), textContent: al }), el("p", {}, el("b", { textContent: preco(i.preco) }), el("span", { className: "s", textContent: marca() }))),
      i.acabou ? el("span", { className: "s", textContent: t("acabou") }) : contador(i)));
  }
}
function desenhaRevisao() {
  const m = id("menu"); m.replaceChildren(el("h2", { textContent: t("revise") }));
  for (const i of dados.itens) if (carrinho[i.id]) {
    const r = el("input", { maxLength: 200, value: carrinho[i.id].obs || "", placeholder: t("recado"), oninput: (e) => { carrinho[i.id].obs = e.target.value; chave = null; salva(); } });
    r.setAttribute("aria-label", t("recado") + " " + i.nome);
    m.append(el("div", { className: "cx" }, el("div", { className: "li" }, el("div", {}, el("h3", { textContent: i.nome }), el("p", { textContent: preco(i.preco * carrinho[i.id].qtd) })), contador(i)), r));
  }
}
function desenhaMeus() {
  const s = id("meus"); s.replaceChildren();
  const vivos = pedidos.filter((p) => !(p.pago && p.estado === "entregue"));
  if (!vivos.length) return;
  s.append(el("h2", { textContent: t("meus") }));
  for (const p of vivos) s.append(el("div", { className: "cx li" }, el("div", {}, el("h3", { textContent: t("senha") + " " + p.senha }),
    el("p", { className: p.estado === "pronto" ? "ok" : p.estado === "cancelado" ? "er" : "", textContent: t(p.estado) + (p.pago ? " · " + t("pago") : "") }),
    el("p", { className: "s", textContent: p.itens.map((i) => i.qtd + "× " + i.nome + (i.obs ? " (" + i.obs + ")" : "")).join(", ") })),
    p.estado === "aguardando" ? el("button", { textContent: t("desistir"), onclick: () => agir("cliente/desistir", { pedido: p.id }) }) : null));
  const soma = vivos.filter((p) => p.estado !== "cancelado" && !p.pago).reduce((a, p) => a + p.total, 0);
  if (soma && conta) for (const p of conta.impostos) s.append(el("p", { className: "s", textContent: t("imposto") + " " + taxa(p.taxa, lg) + (p.modo === "dentro" ? " (" + t("dentro") + ")" : "") + ": " + preco(p.imposto) }));
  if (soma) s.append(el("p", {}, t("total") + ": ", el("b", { textContent: preco(conta ? conta.total : soma) })));
}
function desenha() {
  document.documentElement.lang = lg;
  if (!dados) { id("estado").textContent = !mesa ? t("semqr") : falhou || t("carregando"); return; }
  const linhas = dados.itens.filter((i) => carrinho[i.id]), soma = linhas.reduce((a, i) => a + i.preco * carrinho[i.id].qtd, 0);
  document.title = dados.casa; id("casa").textContent = dados.casa; id("mesa").textContent = t("mesa") + " " + dados.mesa;
  id("estado").textContent = falhou || (dados.aberta ? "" : t("fechada"));
  desenhaMeus(); revisando && linhas.length ? desenhaRevisao() : desenhaMenu();
  id("pe").hidden = false;
  id("barra").replaceChildren(...(revisando && linhas.length
    ? [el("button", { textContent: t("voltar"), onclick: () => { revisando = false; desenha(); } }), el("button", { className: "p", id: "enviar", disabled: ocupado || !dados.aberta, textContent: t("enviar") + " · " + preco(soma) + marca(), onclick: envia })]
    : linhas.length ? [el("button", { className: "p", id: "pedir", textContent: t("pedir") + " · " + preco(soma) + marca(), onclick: () => { revisando = true; desenha(); scrollTo(0, id("menu").offsetTop - 80); } })]
    : [el("button", { textContent: t("chamar"), onclick: () => chama("equipe") }), el("button", { textContent: t("conta"), onclick: () => chama("conta") })]));
}
async function chama(tipo) { const r = await pedirAoServidor("cliente/chamar", CAB, { tipo }); aviso(r.ok ? t("chamou") : motivo(r)); }
async function agir(c, corpo) { const r = await pedirAoServidor(c, CAB, corpo); if (!r.ok) aviso(motivo(r)); await atualiza(true); }
async function envia() {
  if (ocupado) return;
  ocupado = true; chave = chave || sorteio(); salva(); desenha();          // a mesma chave até ter resposta: tocar de novo não duplica
  const itens = dados.itens.filter((i) => carrinho[i.id]).map((i) => ({ item: i.id, qtd: carrinho[i.id].qtd, obs: carrinho[i.id].obs || "" }));
  const r = await pedirAoServidor("cliente/pedir", CAB, { chave, itens });
  ocupado = false;
  if (r.ok) { carrinho = {}; chave = null; revisando = false; salva(); aviso(t("enviado")); scrollTo(0, 0); } else if (r.cod >= 400 && r.cod < 500) aviso(motivo(r)); else aviso(t("repete"));
  await atualiza(true);
}
let voltas = 0;
async function atualiza(tudo) {
  if (!mesa) return desenha();
  const antes = JSON.stringify([dados, pedidos, conta, falhou]);
  if (tudo || !dados || voltas % 6 === 0) { const c = await pedirAoServidor("cliente/cardapio", CAB); if (c.ok) dados = c; falhou = c.ok ? false : c.cod === 404 ? motivo(c) : t("sem"); if (c.cod === 404) dados = null; }
  if (dados) { const p = await pedirAoServidor("cliente/pedidos", CAB); if (p.ok) { pedidos = p.pedidos; conta = p.conta || null; } }
  voltas++;
  if (!dados) id("pe").hidden = true;
  if (JSON.stringify([dados, pedidos, conta, falhou]) !== antes && !(document.activeElement && document.activeElement.tagName === "INPUT")) desenha();
}
for (const k of Object.keys(T)) id("idioma").append(el("option", { value: k, textContent: NOMES[k], selected: k === lg }));
id("idioma").onchange = (e) => { lg = e.target.value; guarda("casa_idioma", lg); desenha(); };
addEventListener("hashchange", () => location.reload());
document.addEventListener("visibilitychange", () => { if (!document.hidden) atualiza(true); });
setInterval(() => { if (!document.hidden && !ocupado) atualiza(false); }, 8000);
desenha(); atualiza(true);
