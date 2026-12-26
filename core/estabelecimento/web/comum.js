// SPDX-License-Identifier: AGPL-3.0-or-later
"use strict";
// Todo texto entra por textContent: nome de prato ou recado nunca vira código na página.
function el(tag, props, ...filhos) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) k in e ? (e[k] = v) : e.setAttribute(k, v);
  e.append(...filhos.filter((f) => f !== null && f !== undefined));
  return e;
}
const EXPLICA = ["pt", "en", "ja"];         // idiomas em que o servidor explica a recusa; nos outros, a página usa a frase dela
const id = (x) => document.getElementById(x);
function guarda(k, v) {                       // aba anônima pode recusar: segue só na memória
  try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { guarda.m = guarda.m || {}; if (v === undefined) return guarda.m[k] || null; guarda.m[k] = v; }
}
function sorteio() { return Array.from(crypto.getRandomValues(new Uint8Array(20)), (b) => b.toString(16).padStart(2, "0")).join(""); }
function dinheiro(v, moeda, idioma) {
  try {
    const f = new Intl.NumberFormat(idioma, { style: "currency", currency: moeda });
    return f.format(v / 10 ** f.resolvedOptions().maximumFractionDigits);
  } catch (e) { return String(v); }
}
function taxa(t, idioma) { return new Intl.NumberFormat(idioma, { style: "percent", maximumFractionDigits: 3 }).format(t / 100000); }
let _tAviso;
function aviso(t) { const a = id("aviso"); a.textContent = t; a.hidden = false; clearTimeout(_tAviso); _tAviso = setTimeout(() => (a.hidden = true), 5000); }
async function pedirAoServidor(caminho, cabecalhos, corpo) {
  const c = new AbortController(), t = setTimeout(() => c.abort(), 15000);
  try {
    const r = await fetch("/api/casa/" + caminho, { method: corpo ? "POST" : "GET", signal: c.signal, cache: "no-store", credentials: "omit",
      headers: { ...cabecalhos, ...(corpo ? { "Content-Type": "application/json" } : {}) }, body: corpo ? JSON.stringify(corpo) : undefined });
    const d = await r.json();
    return { ...d, cod: r.status };
  } catch (e) { return { ok: false, cod: 0 }; } finally { clearTimeout(t); }
}
