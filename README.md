# MONAD Establishment 🦉

The core of a management system for small businesses, starting with restaurants. Part of [MONAD](https://monadlabs.org).

**Status: under construction.** It records payments but does not move money by itself, and its receipts are not tax invoices. Try it, but do not rely on it alone to run a real business yet.

| File | What it does |
|---|---|
| `casa.py` | One shop: menu, orders, append-only stock ledger, recipe costs, margin, low-stock warnings |
| `codigos.py` | Barcodes: EAN-8, EAN-13, UPC-A, GTIN-14 and common GS1-128 fields (expiry, lot, weight) |
| `pesquisa.py` | Looks a barcode up in the Open Food Facts databases and returns a draft for a person to confirm |
| `portas.py` | Flask routes: table QR for customers, staff devices (kitchen, dining room, cashier) and the owner |
| `servidor.py` | The shop's own server: owner's signed access, daily backup, restore |
| `frases.py` | Refusal messages in English and Japanese |
| `estacoes.py` | Devices with their own Ed25519 key and a role chosen by the owner; append-only log of who did what |
| `imposto.py` | Sales tax by item, by date, eat-in or take-away, included or added. The shop owner confirms the rates |
| `conselho.py` | A short interview, set-up suggestions, and what the shop's own numbers show. Runs on the shop's server; says nothing without enough history |
| `entrega.py` | Optional bridge to MONAD Delivery. The shop calls out; nobody calls in. Its key cannot move money |
| `web/` | The customer menu (pt, en, es, fr, ja) and the staff screen (same languages). Plain HTML and JavaScript, no framework |
| `rede.py` | Several shops: stock across branches, transfers checked on arrival, sales by region |

Money is kept in whole cents and stock in whole units. Tables and staff devices have their own keys, stored only as a hash.
The owner is whoever your application says signed the request: pass that function to `portas(folder, wallet)`. Code comments are in Portuguese.

```bash
pip install -r requirements.txt pytest
pytest
```

Taxes, licences and customer data are the responsibility of whoever runs the shop. The tax calculator, receipts and suggestions are a help and can be wrong: check with your accountant.

Product data comes from [Open Food Facts](https://world.openfoodfacts.org) (ODbL). It can be wrong: always check allergens on the label.

## Run your own shop server

Your data stays on your computer. MONAD only provides the program. You need a computer that stays on in the shop.

**The easy way:** [download the program](https://github.com/claudiomilk-cmd/monad-estabelecimento/releases) for Windows (`monad-loja.exe`) or Linux (`monad-loja-linux`; allow it to run in the file properties) and double-click it. A page opens with the code to scan. Windows will warn that the publisher is unknown, because the program is not signed yet: compare its SHA-256 with the one on the download page. If the firewall asks, allow it on **private networks**. Leave the program's window open while the shop is working.

**With Python 3.10 or newer** (Linux and Windows; not tested on Mac):

```bash
git clone https://github.com/claudiomilk-cmd/monad-estabelecimento
cd monad-estabelecimento
python3 -m venv venv && venv/bin/pip install -r requirements.txt
venv/bin/python -m core.estabelecimento
```

1. The first run shows the owner's QR code. In the MONAD app (version 7.10.40 or newer): **More → My business → Connect to my server**. Never show this QR to anyone.
2. Create the menu, then the tables. Each table gets a QR code to print. Customers must be on the shop's Wi-Fi, unless you set up https.
3. **Give this computer a fixed address on your router.** The printed QR codes contain it; if it changes, they stop working.
4. Data lives in `~/monad-casa`, with a daily backup kept for 30 days. Send the backups to another disk: `--copias /path/to/other/disk`.

| Need | Command (after `venv/bin/python -m core.estabelecimento`) |
|---|---|
| Show the owner's QR again | `--parear` |
| Lost phone: replace the owner's key | `--nova-chave` |
| Restore a backup | `--restaurar ~/monad-casa/copias/2026-12-26` |
| Public address, behind your own https proxy | `--endereco https://shop.example` |

**Security.** The owner's key is never sent over the network: each request carries a signature that works once. Over plain `http`, everything else (orders, sales, table and staff keys) can be read by someone listening on the same Wi-Fi. Use a password-protected network, or https. Backups are not encrypted.

## Em português

Um sistema de gestão para pequenos comércios, começando por restaurantes. **Versão inicial:** registra pagamentos, mas não movimenta dinheiro sozinho, e o recibo não é nota fiscal. Impostos, licenças e a guarda dos dados são responsabilidade de quem usa.

**Os dados ficam no seu computador; o MONAD só fornece o programa.** Você precisa de um computador que fique ligado na loja.

**O jeito fácil:** [baixe o programa](https://github.com/claudiomilk-cmd/monad-estabelecimento/releases) para Windows (`monad-loja.exe`) ou Linux (`monad-loja-linux`; permita a execução nas propriedades do arquivo) e dê dois cliques. Abre uma página com o QR para ler. O Windows vai avisar que o autor é desconhecido, porque o programa ainda não é assinado: compare o SHA-256 com o da página de download. Se o firewall perguntar, permita em **redes privadas**. Deixe a janela do programa aberta enquanto a loja funciona.

1. Na primeira vez aparece o QR do dono. No app MONAD (7.10.40 ou mais novo): **Mais → Meu estabelecimento → Ligar ao meu servidor**. Não mostre esse QR a ninguém.
2. Monte o cardápio e crie as mesas: cada uma ganha um QR para imprimir. O cliente precisa estar no Wi-Fi da loja, a não ser que você configure https.
3. **Dê a este computador um endereço fixo no roteador.** Ele vai impresso nos QR; se mudar, eles param de funcionar.
4. Os dados ficam em `~/monad-casa`, com uma cópia por dia guardada por 30 dias. Mande as cópias para outro disco com `--copias`.

**Segurança.** A chave do dono nunca passa pela rede. Em `http`, o resto (pedidos, vendas, chaves das mesas e da equipe) pode ser lido por quem estiver escutando no mesmo Wi-Fi: use rede com senha ou https. As cópias não são cifradas.

## 日本語

小さなお店のための管理ソフトです（まずは飲食店から）。**初期バージョン：** 支払いの記録はできますが、送金は行いません。発行されるレシートは税務上の請求書ではありません。税務・許可・データ管理は利用者の責任です。

**データはお店のパソコンに保存されます。MONADはプログラムを提供するだけです。** お店で常に電源が入っているパソコンが必要です。

**かんたんな方法：** [プログラムをダウンロード](https://github.com/claudiomilk-cmd/monad-estabelecimento/releases)し（Windowsは `monad-loja.exe`、Linuxは `monad-loja-linux`）、ダブルクリックしてください。読み取り用のコードが表示されます。まだ署名がないため、Windowsが「発行元不明」と警告します。ダウンロードページのSHA-256と照合してください。ファイアウォールの確認が出たら**プライベートネットワーク**を許可してください。営業中はプログラムの画面を閉じないでください。

1. 初回起動時にオーナー用QRコードが表示されます。MONADアプリ（7.10.40以降）の「マイビジネス」から読み取ってください。他の人には見せないでください。
2. メニューとテーブルを作成し、テーブルごとのQRコードを印刷します。httpsを設定しない場合、お客様はお店のWi-Fiに接続する必要があります。
3. **ルーターでこのパソコンのアドレスを固定してください。** 変わると印刷したQRコードが使えなくなります。
4. データは `~/monad-casa` に保存され、毎日のバックアップを30日分保管します。`--copias` で別のディスクに保存できます。

**安全性：** オーナーの鍵がネットワークに送信されることはありません。`http` では、それ以外の情報（注文、売上、テーブルやスタッフの鍵）は同じWi-Fi上で読み取られる可能性があります。パスワード付きのネットワークかhttpsをお使いください。バックアップは暗号化されません。

## License

[AGPL-3.0-or-later](LICENSE). If you change it and offer it to people over a network, you must offer them your changed source code too.

This license covers this repository only, not the other parts of MONAD.
