// SPDX-License-Identifier: AGPL-3.0-or-later
"use strict";
if (location.hash.length > 1) { guarda("casa_equipe", location.hash.slice(1)); history.replaceState(null, "", location.pathname); }   // a chave some da barra de endereço
const CAB = { "X-Casa-Equipe": guarda("casa_equipe") || "" };
const NOME = { aguardando: "Esperando aceite", aceito: "Na fila", preparando: "Preparando", pronto: "Pronto" };
const PASSO = { aguardando: ["aceito", "Aceitar"], aceito: ["preparando", "Começar"], preparando: ["pronto", "Pronto"], pronto: ["entregue", "Entregue"] };
const PAPEL = { cozinha: "Cozinha", salao: "Salão", caixa: "Caixa" };
let d = null, visto = "", confirma = null;
async function agir(c, corpo) { const r = await pedirAoServidor("equipe/" + c, CAB, corpo); confirma = null; if (!r.ok) aviso(r.erro || "Sem conexão: nada mudou. Tente de novo."); visto = ""; await atualiza(); }
const pergunta = (k) => { confirma = k; desenha(); };
function cartao(p) {
  const min = Math.max(0, Math.floor((d.agora - p.ts) / 60)), [prox, rotulo] = PASSO[p.estado], coz = d.papel === "cozinha", k = "p" + p.id;
  const pode = !coz || prox === "preparando" || prox === "pronto";
  const botoes = confirma === k
    ? [el("button", { textContent: "Não fazer a comida", onclick: () => agir("andar", { pedido: p.id, estado: "cancelado" }) }), p.estado === "preparando" ? el("button", { textContent: "Já foi feita (perda)", onclick: () => agir("andar", { pedido: p.id, estado: "cancelado", usado: true }) }) : null, el("button", { textContent: "Voltar", onclick: () => pergunta(null) })]
    : [pode ? el("button", { className: "p", textContent: rotulo, onclick: () => agir("andar", { pedido: p.id, estado: prox }) }) : null, !coz && p.estado !== "pronto" ? el("button", { textContent: "Cancelar", onclick: () => pergunta(k) }) : null];
  return el("div", { className: "cx" }, el("div", { className: "li" }, el("div", { className: "gd", textContent: p.mesa ? "Mesa " + p.mesa : p.canal }), el("span", { className: min >= 15 ? "er" : "s", textContent: min + " min" })),
    el("p", { className: p.estado === "aguardando" ? "av" : "s", textContent: "Pedido " + p.senha + " · " + NOME[p.estado] }),
    ...p.itens.map((i) => el("div", {}, el("p", {}, el("b", { textContent: i.qtd + "× " + i.nome })), i.obs ? el("p", { className: "av", textContent: "⚠ " + i.obs }) : null)), el("div", { className: "bt" }, ...botoes));
}
function desenha() {
  if (!d) return;
  const din = (v) => dinheiro(v, d.moeda, navigator.language);
  id("casa").textContent = d.casa; id("papel").textContent = PAPEL[d.papel];
  id("chamados").replaceChildren(...d.chamados.map((c) => el("div", { className: "cx li" }, el("div", { className: "gd", textContent: "Mesa " + c.mesa + (c.tipo === "conta" ? " pediu a conta" : " chamou") }), el("button", { className: "p", textContent: "Atendi", onclick: () => agir("atender", { chamado: c.id }) }))));
  id("pedidos").replaceChildren(el("h2", { textContent: d.pedidos.length ? "Pedidos" : "Nenhum pedido agora" }), el("div", { className: "gr" }, ...d.pedidos.map(cartao)));
  id("contas").replaceChildren(...(d.contas.length ? [el("h2", { textContent: "Contas abertas" }), el("div", { className: "gr" }, ...d.contas.map((c) => el("div", { className: "cx" }, el("div", { className: "li" }, el("div", { className: "gd", textContent: "Mesa " + c.mesa }), el("b", { textContent: din(c.total) })),
    el("div", { className: "bt" }, ...(confirma === "c" + c.mesa ? [["dinheiro", "Dinheiro"], ["cartao", "Cartão"], ["outro", "Outro"]].map(([f, n]) => el("button", { textContent: n, onclick: () => agir("conta", { mesa: c.mesa, total: c.total, forma: f }) })).concat(el("button", { textContent: "Voltar", onclick: () => pergunta(null) })) : [el("button", { textContent: "Recebi o pagamento", onclick: () => pergunta("c" + c.mesa) })])))))] : []));
}
async function atualiza() {
  const r = await pedirAoServidor("equipe/painel", CAB);
  if (r.cod === 403) { d = null; id("rede").textContent = r.erro; for (const x of ["chamados", "pedidos", "contas"]) id(x).replaceChildren(); return; }
  id("rede").textContent = r.ok ? "" : "Sem conexão: a lista pode estar atrasada";
  if (!r.ok) return;
  d = r; const agora = JSON.stringify([r.pedidos, r.contas, r.chamados, Math.floor(r.agora / 60)]);
  if (agora !== visto) { visto = agora; desenha(); }
}
setInterval(() => { if (!document.hidden) atualiza(); }, 4000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) atualiza(); });
atualiza();
