# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 MONAD Labs
"""O servidor da própria loja (26/12/2026). Os dados ficam com o estabelecimento; a rede MONAD só fornece o programa.

    python3 -m core.estabelecimento                  liga (na primeira vez cria a chave do dono e mostra o QR para o app)
    python3 -m core.estabelecimento --parear         mostra o QR do dono outra vez
    python3 -m core.estabelecimento --nova-chave     celular perdido: troca a chave; a antiga deixa de valer
    python3 -m core.estabelecimento --restaurar PASTA_DA_COPIA

A chave do dono passa do servidor para o celular só pela tela (QR). Pela rede vai apenas a assinatura de cada pedido, que
vale uma vez e por poucos minutos. O resto (cardápio, vendas, chaves das mesas) vai aberto em http: num Wi-Fi em que você não
confia, ponha https na frente (--endereco https://…).
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, g, jsonify, request

from core.estabelecimento.entrega import cuidar
from core.estabelecimento.frases import dizer
from core.estabelecimento.portas import Freio, portas

PORTA = 8717
FOLGA = 300                            # segundos de diferença aceitos entre os relógios
GUARDAR = 30                           # dias de cópias
DONO = "dono"


def ip_da_rede() -> str:
    """O endereço deste aparelho na rede da loja (nada é enviado: só pergunta ao sistema por onde sairia)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def assinar(chave: str, metodo: str, caminho: str, corpo: bytes, ts: int, nonce: str) -> str:
    t = "\n".join((metodo.upper(), caminho, str(ts), nonce, hashlib.sha256(corpo).hexdigest()))
    return hmac.new(chave.encode(), t.encode(), hashlib.sha256).hexdigest()


class Config:
    def __init__(self, pasta: str | Path):
        self.pasta = Path(pasta)
        self.pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.arq = self.pasta / "servidor.json"
        try:
            self.d = json.loads(self.arq.read_text(encoding="utf-8"))
        except FileNotFoundError:                          # arquivo estragado NÃO vira chave nova calada: o erro aparece
            self.d = {}
        if not self.d.get("chave"):
            self.nova_chave()

    def gravar(self) -> None:
        t = self.arq.with_suffix(".novo")
        with open(os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(self.d, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(t, self.arq)

    def nova_chave(self) -> None:
        self.d["chave"] = secrets.token_urlsafe(32)
        self.gravar()

    def parear(self, endereco: str) -> str:
        return f"monadcasa:{endereco}#{self.d['chave']}"


class Porteiro:
    """Reconhece o dono pela assinatura do pedido."""

    def __init__(self, chave: str):
        self.chave, self.nasci, self.usados, self.m = chave, time.time(), {}, threading.Lock()
        self.erradas = Freio(60)

    def dono(self) -> str | None:
        if "casa_dono" not in g:                           # a porta pergunta mais de uma vez no mesmo pedido
            g.casa_dono = DONO if self._confere() else None
        return g.casa_dono

    def _confere(self) -> bool:
        m = re.fullmatch(r"(\d{10})\.([A-Za-z0-9_-]{16,64})\.([0-9a-f]{64})", request.headers.get("X-Casa-Dono", ""))
        if not m:
            return False
        ts, nonce, agora = int(m[1]), m[2], time.time()
        caminho = request.full_path.rstrip("?")
        if not hmac.compare_digest(assinar(self.chave, request.method, caminho, request.get_data(), ts, nonce), m[3]):
            g.casa_errou = True
            return False
        # o que foi assinado antes de o servidor ligar não vale: a lista de usados não sobrevive ao reinício
        if abs(agora - ts) > FOLGA or ts < int(self.nasci):
            g.casa_relogio = True
            return False
        with self.m:
            self.usados = {k: v for k, v in self.usados.items() if v > agora - 2 * FOLGA} if len(self.usados) > 5000 else self.usados
            if nonce in self.usados:
                return False
            self.usados[nonce] = agora
        return True


def criar_app(pasta: str | Path, chave: str) -> Flask:
    app = Flask("casa")
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    porteiro = Porteiro(chave)
    bp = portas(Path(pasta) / "casas", porteiro.dono)
    app.register_blueprint(bp)
    app.cartorio = bp.cartorio

    @app.before_request
    def _dono():
        if not request.path.startswith("/api/casa/dono/"):
            return None
        if porteiro.dono():
            return None
        def fala(t):
            return dizer(t, request.headers.get("X-Casa-Idioma") or request.headers.get("Accept-Language", "pt"))
        if g.get("casa_errou") and porteiro.erradas.passou(request.remote_addr or ""):
            return jsonify({"ok": False, "erro": fala("muitas tentativas")}), 429
        # "agora": o app acerta a diferença de relógio e tenta de novo; quem não tem a chave não ganha nada com isso
        return jsonify({"ok": False, "erro": fala("este aparelho não está ligado a esta loja"), "agora": int(time.time()),
                        "relogio": bool(g.get("casa_relogio"))}), 401

    @app.route("/api/casa/estou")
    def estou():
        return jsonify({"ok": True, "monadcasa": 1})

    @app.after_request
    def _cabecalhos(r):
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            r.headers["Cache-Control"] = "no-store"
        return r

    return app


# ── cópia de segurança ─────────────────────────────────────────────────────
def _sao(arq: Path) -> bool:
    c = sqlite3.connect(arq)
    try:
        return c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False
    finally:
        c.close()


def copiar(pasta: str | Path, destino: str | Path | None = None, agora: float | None = None) -> Path:
    """Uma cópia por dia, com a loja funcionando. Só fica depois de conferida; as com mais de GUARDAR dias saem."""
    raiz = Path(destino) if destino else Path(pasta) / "copias"
    raiz.mkdir(parents=True, exist_ok=True, mode=0o700)
    dia = time.strftime("%Y-%m-%d", time.localtime(agora))
    final, tmp = raiz / dia, raiz / f".{dia}.fazendo"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(mode=0o700)
    for arq in sorted((Path(pasta) / "casas").glob("*.db")):
        de, para = sqlite3.connect(arq, timeout=30), sqlite3.connect(tmp / arq.name)
        try:
            de.backup(para)
        finally:
            para.close()
            de.close()
        if not _sao(tmp / arq.name):
            raise RuntimeError(f"a cópia de {arq.name} saiu estragada")
    if final.exists():
        shutil.rmtree(final)
    _mover(tmp, final)
    dias = sorted(p for p in raiz.iterdir() if p.is_dir() and re.fullmatch(r"\d{4}-\d\d-\d\d", p.name))
    for velha in dias[:-GUARDAR]:
        shutil.rmtree(velha)
    return final


def restaurar(pasta: str | Path, copia: str | Path) -> Path | None:
    """Troca os dados pelos da cópia (com o servidor desligado). Os de agora ficam guardados ao lado, nunca apagados."""
    copia, casas = Path(copia), Path(pasta) / "casas"
    arqs = sorted(copia.glob("*.db"))
    if not (copia / "indice.db").is_file() or not all(_sao(a) for a in arqs):
        raise RuntimeError("esta pasta não é uma cópia inteira")
    antes = None
    novo = casas.with_name("casas.chegando")
    shutil.rmtree(novo, ignore_errors=True)
    novo.mkdir(mode=0o700, parents=True)
    for a in arqs:
        shutil.copy2(a, novo / a.name)
    if casas.exists():
        antes = casas.with_name(time.strftime("casas.antes-%Y%m%d-%H%M%S"))
        _mover(casas, antes)
    try:
        _mover(novo, casas)
    except OSError:
        if antes:
            _mover(antes, casas)                           # volta como estava
        raise
    return antes


def _mover(de: Path, para: Path, segundos: float = 15) -> None:
    """No Windows, o antivírus segura os arquivos por instantes: insiste antes de desistir."""
    fim = time.time() + segundos
    while True:
        try:
            de.rename(para)
            return
        except PermissionError:
            if time.time() > fim:
                raise
            time.sleep(0.3)


def _copias_todo_dia(pasta: Path, destino: str | None) -> None:
    feito = None
    while True:
        hoje = time.strftime("%Y-%m-%d")
        if hoje != feito:
            try:
                copiar(pasta, destino)
                feito = hoje
            except Exception as e:                         # disco cheio, pendrive fora: avisa e tenta de novo
                print(f"!! cópia de segurança falhou: {e}", file=sys.stderr, flush=True)
        time.sleep(600)


def _ocupada(porta: int) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", porta)) == 0


_PAGINA = """<!doctype html><html lang="{lg}"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>MONAD</title><style>body{{font:18px/1.5 system-ui,sans-serif;max-width:640px;margin:32px auto;padding:0 20px;color:#14162B}}
svg{{width:300px;height:300px;display:block;margin:20px 0}}li{{margin:8px 0}}.a{{background:#FFF3D6;padding:12px 16px;border-radius:10px}}</style>
<h1>{titulo}</h1><ol>{passos}</ol>{qr}<p class="a">{aviso}</p><p>{endereco}</p></html>"""
_TEXTOS = {
    "pt": ("Ligue o seu celular à loja", ("No app MONAD, abra Mais → Meu estabelecimento.", "Toque em “Ligar ao meu servidor” e leia este QR.",
           "Deixe este computador ligado enquanto a loja funciona."), "Não mostre este QR a ninguém: ele dá controle total da loja.", "Endereço da loja: "),
    "en": ("Connect your phone to the shop", ("In the MONAD app, open More → My business.", "Tap “Connect to my server” and scan this code.",
           "Keep this computer on while the shop is open."), "Do not show this code to anyone: it gives full control of the shop.", "Shop address: "),
    "ja": ("スマートフォンをお店に接続", ("MONADアプリで「マイビジネス」を開きます。", "「マイサーバーに接続」を押して、このコードを読み取ります。",
           "営業中はこのパソコンの電源を入れたままにしてください。"), "このコードは他の人に見せないでください。お店のすべてを操作できます。", "お店のアドレス："),
}


def pagina_do_qr(pasta: Path, texto: str, endereco: str, idioma: str) -> Path:
    """O QR do dono num arquivo só deste computador: a chave não passa por nenhum servidor, nem local."""
    import io

    import qrcode
    import qrcode.image.svg
    q = qrcode.QRCode(border=4)
    q.add_data(texto)
    b = io.BytesIO()
    q.make_image(image_factory=qrcode.image.svg.SvgPathImage).save(b)
    svg = re.sub(r"<\?xml.*?\?>", "", b.getvalue().decode())
    lg = idioma[:2].lower() if idioma[:2].lower() in _TEXTOS else "en"
    titulo, passos, aviso, fim = _TEXTOS[lg]
    arq = pasta / "ligar.html"
    with open(os.open(arq, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(_PAGINA.format(lg=lg, titulo=titulo, passos="".join(f"<li>{x}</li>" for x in passos), qr=svg, aviso=aviso, endereco=fim + html.escape(endereco)))
    return arq


def _abrir_pagina(pasta: Path, texto: str, endereco: str) -> None:
    import webbrowser
    try:
        webbrowser.open(pagina_do_qr(pasta, texto, endereco, _idioma()).as_uri())
    except Exception as e:                                 # sem navegador: o QR do terminal continua valendo
        print(f"(página não abriu: {e})", file=sys.stderr)


# ── abrir junto com o computador ───────────────────────────────────────────
def arquivo_de_inicio() -> Path:
    if os.name == "nt":
        return Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup/monad-loja.cmd"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "monad-loja.desktop"


def iniciar_junto(pasta: Path, ligar: bool, arq: Path | None = None) -> Path:
    arq = arq or arquivo_de_inicio()
    if not ligar:
        arq.unlink(missing_ok=True)
        return arq
    prog = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "core.estabelecimento"]
    args = [*prog, "--pasta", str(Path(pasta).resolve())]
    if any(c in a for a in args for c in '"\r\n'):
        raise RuntimeError("nome de pasta com aspas")
    arq.parent.mkdir(parents=True, exist_ok=True)
    if arq.suffix == ".cmd":
        linha = " ".join(f'"{a}"' for a in args).replace("%", "%%")
        t = f'@echo off\r\nchcp 65001 >nul\r\nstart "MONAD Loja" /min {linha}\r\n'       # 65001: pasta com acento
    else:
        def aspas(a):
            return '"' + re.sub(r'([\\\\`$])', r"\\\1", a).replace("\\", "\\\\").replace("%", "%%") + '"'
        dir_ = "" if getattr(sys, "frozen", False) else f"Path={Path(__file__).resolve().parents[2]}\n"
        t = f"[Desktop Entry]\nType=Application\nName=MONAD Loja\nExec={' '.join(map(aspas, args))}\n{dir_}Terminal=false\n"
    arq.write_bytes(t.encode("utf-8"))
    return arq


_PERGUNTA = {"pt": "Abrir a loja sozinha quando este computador ligar?", "en": "Start the shop automatically when this computer turns on?",
             "ja": "パソコンの起動時にお店を自動で開始しますか？"}


def _perguntar_inicio(pasta: Path, idioma: str) -> bool | None:
    """Uma vez só, numa janela do sistema. None = não deu para perguntar."""
    import subprocess
    p = _PERGUNTA.get(idioma[:2].lower(), _PERGUNTA["en"])
    if os.name == "nt":
        import ctypes
        r = ctypes.windll.user32.MessageBoxW(None, p, "MONAD Loja", 0x4 | 0x20 | 0x10000)          # sim/não, pergunta, na frente
        sim = {6: True, 7: False}.get(r)
    elif shutil.which("zenity"):
        r = subprocess.run(["zenity", "--question", "--title=MONAD Loja", f"--text={p}"], capture_output=True).returncode
        sim = {0: True, 1: False}.get(r)
    else:
        return None
    if sim is not None:
        iniciar_junto(pasta, sim)
    return sim


def _idioma() -> str:
    import locale
    i = os.environ.get("LANG") or locale.getlocale()[0] or "en"
    return {"Portuguese": "pt", "Japanese": "ja"}.get(i.split("_")[0], i)                           # nomes do Windows


def _mostrar_qr(texto: str) -> None:
    try:
        import qrcode
        q = qrcode.QRCode(border=2)
        q.add_data(texto)
        q.print_ascii(invert=True)
    except (ImportError, UnicodeEncodeError):
        pass
    print(texto, "\n", flush=True)


def main(argv: list[str] | None = None) -> int:
    a = argparse.ArgumentParser(prog="python3 -m core.estabelecimento", description="Servidor MONAD da sua loja / your shop's own MONAD server")
    a.add_argument("--pasta", default=str(Path.home() / "monad-casa"), help="onde ficam os dados / data folder")
    a.add_argument("--porta", type=int, help=f"padrão / default: {PORTA}")
    a.add_argument("--endereco", help="endereço que os clientes abrem / address customers open (https://…)")
    a.add_argument("--copias", help="outra pasta para as cópias, de preferência noutro disco / backup folder on another disk")
    a.add_argument("--parear", action="store_true", help="mostra o QR do dono / show the owner's QR")
    a.add_argument("--nova-chave", action="store_true", help="troca a chave do dono / replace the owner's key")
    a.add_argument("--janela", action="store_true", help="abre a página com o QR do dono / open the page with the owner's QR")
    a.add_argument("--iniciar-junto", choices=("sim", "nao"), help="abrir quando o computador ligar / start with the computer")
    a.add_argument("--restaurar", metavar="PASTA", help="volta uma cópia / restore a backup")
    for saida in (sys.stdout, sys.stderr):                 # terminal do Windows sem estes sinais: troca por "?" em vez de cair
        if saida is not None and hasattr(saida, "reconfigure"):
            saida.reconfigure(errors="replace")
    o = a.parse_args(argv)
    o.janela = o.janela or (getattr(sys, "frozen", False) and len(sys.argv) == 1)       # dois cliques no programa
    try:
        c = Config(o.pasta)
    except ValueError:
        print(f"{Path(o.pasta) / 'servidor.json'} está estragado / is damaged", file=sys.stderr)
        return 1
    porta = o.porta or c.d.get("porta") or PORTA
    if o.endereco is not None:
        u = urlsplit(o.endereco)
        if o.endereco and (u.scheme not in ("http", "https") or not u.hostname or u.query or u.fragment or u.path.strip("/")):
            print("endereço inválido / invalid address (ex.: https://loja.example)", file=sys.stderr)
            return 2
        c.d["endereco"] = o.endereco.rstrip("/")
    if o.copias:
        c.d["copias"] = str(Path(o.copias).resolve())
    c.d["porta"] = porta
    ligado = _ocupada(porta)
    if (o.restaurar or o.nova_chave) and ligado:
        print("desligue o servidor antes / stop the server first", file=sys.stderr)
        return 1
    if o.restaurar:
        try:
            antes = restaurar(c.pasta, o.restaurar)
        except (RuntimeError, OSError) as e:
            print(f"não restaurei, nada mudou / not restored, nothing changed: {e}", file=sys.stderr)
            return 1
        print(f"pronto / done. Antes / previous: {antes}")
        return 0
    if o.iniciar_junto:
        print(iniciar_junto(c.pasta, o.iniciar_junto == "sim"))
        c.d["perguntei"] = True
        c.gravar()
        return 0
    if o.nova_chave:
        c.nova_chave()
    c.gravar()
    endereco = c.d.get("endereco") or f"http://{ip_da_rede()}:{porta}"
    if o.parear or o.nova_chave or not c.d.get("ligou"):
        print("\nDono: no app MONAD → Meu estabelecimento → Ligar ao meu servidor. Não mostre este QR a ninguém."
              "\nOwner: MONAD app → My business → Connect to my server. Do not show this QR to anyone.\n")
        _mostrar_qr(c.parear(endereco))
        if o.parear or o.nova_chave:
            return 0
    if o.janela:
        _abrir_pagina(c.pasta, c.parear(endereco), endereco)
    if ligado:
        print(f"a porta {porta} já está em uso / port in use", file=sys.stderr)
        return 1
    c.d["ligou"] = True
    c.gravar()
    if o.janela and not c.d.get("perguntei"):
        def perguntar():
            if _perguntar_inicio(c.pasta, _idioma()) is not None:
                c.d["perguntei"] = True
                c.gravar()
        threading.Thread(target=perguntar, daemon=True).start()
    app = criar_app(c.pasta, c.d["chave"])
    threading.Thread(target=_copias_todo_dia, args=(c.pasta, c.d.get("copias")), daemon=True).start()
    threading.Thread(target=cuidar, args=(app.cartorio,), daemon=True).start()
    print(f"Loja ligada / shop online: {endereco}\nDados / data: {c.pasta}", flush=True)
    from waitress import serve
    serve(app, host="0.0.0.0", port=porta, threads=16, ident="monad-casa")
    return 0
