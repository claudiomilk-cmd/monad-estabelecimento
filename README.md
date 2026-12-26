# MONAD Establishment 🦉

The core of a management system for small businesses, starting with restaurants. Part of [MONAD](https://monadlabs.org).

**Status: under construction.** It does not process payments, issue tax receipts or manage user accounts. Try it, but do not rely on it alone to run a real business yet.

| File | What it does |
|---|---|
| `casa.py` | One shop: menu, orders, append-only stock ledger, recipe costs, margin, low-stock warnings |
| `codigos.py` | Barcodes: EAN-8, EAN-13, UPC-A, GTIN-14 and common GS1-128 fields (expiry, lot, weight) |
| `pesquisa.py` | Looks a barcode up in the Open Food Facts databases and returns a draft for a person to confirm |
| `portas.py` | Flask routes: table QR for customers, staff devices (kitchen, dining room, cashier) and the owner |
| `servidor.py` | The shop's own server: owner's signed access, daily backup, restore |
| `frases.py` | Refusal messages in English and Japanese |
| `web/` | The customer menu (pt, en, es, fr, ja) and the staff screen (same languages). Plain HTML and JavaScript, no framework |
| `rede.py` | Several shops: stock across branches, transfers checked on arrival, sales by region |

Money is kept in whole cents and stock in whole units. Tables and staff devices have their own keys, stored only as a hash.
The owner is whoever your application says signed the request: pass that function to `portas(folder, wallet)`. Code comments are in Portuguese.

```bash
pip install -r requirements.txt pytest
pytest
```

Product data comes from [Open Food Facts](https://world.openfoodfacts.org) (ODbL). It can be wrong: always check allergens on the label.

## Run your own shop server

Your data stays on your computer. MONAD only provides the program. You need a computer that stays on in the shop, with Python 3.10 or newer (tested on Linux; not yet tested on Windows or Mac).

```bash
git clone https://github.com/claudiomilk-cmd/monad-estabelecimento
cd monad-estabelecimento
python3 -m venv venv && venv/bin/pip install -r requirements.txt
venv/bin/python -m core.estabelecimento
```

1. The first run shows the owner's QR code. In the MONAD app (version 7.10.39 or newer): **More → My business → Connect to my server**. Never show this QR to anyone.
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

Um sistema de gestão para pequenos comércios, começando por restaurantes. **Versão inicial:** não processa pagamentos nem emite nota fiscal.

**Os dados ficam no seu computador; o MONAD só fornece o programa.** Você precisa de um computador que fique ligado na loja, com Python 3.10 ou mais novo (testado no Linux; ainda não testado no Windows nem no Mac). Use os mesmos comandos acima.

1. Na primeira vez aparece o QR do dono. No app MONAD (7.10.39 ou mais novo): **Mais → Meu estabelecimento → Ligar ao meu servidor**. Não mostre esse QR a ninguém.
2. Monte o cardápio e crie as mesas: cada uma ganha um QR para imprimir. O cliente precisa estar no Wi-Fi da loja, a não ser que você configure https.
3. **Dê a este computador um endereço fixo no roteador.** Ele vai impresso nos QR; se mudar, eles param de funcionar.
4. Os dados ficam em `~/monad-casa`, com uma cópia por dia guardada por 30 dias. Mande as cópias para outro disco com `--copias`.

**Segurança.** A chave do dono nunca passa pela rede. Em `http`, o resto (pedidos, vendas, chaves das mesas e da equipe) pode ser lido por quem estiver escutando no mesmo Wi-Fi: use rede com senha ou https. As cópias não são cifradas.

## 日本語

小さなお店のための管理ソフトです（まずは飲食店から）。**初期バージョン：** 決済処理や領収書の発行には対応していません。

**データはお店のパソコンに保存されます。MONADはプログラムを提供するだけです。** お店で常に電源が入っているパソコンと Python 3.10 以降が必要です（Linuxで動作確認済み。WindowsとMacは未確認）。上のコマンドで起動してください。

1. 初回起動時にオーナー用QRコードが表示されます。MONADアプリ（7.10.39以降）の「マイビジネス」から読み取ってください。他の人には見せないでください。
2. メニューとテーブルを作成し、テーブルごとのQRコードを印刷します。httpsを設定しない場合、お客様はお店のWi-Fiに接続する必要があります。
3. **ルーターでこのパソコンのアドレスを固定してください。** 変わると印刷したQRコードが使えなくなります。
4. データは `~/monad-casa` に保存され、毎日のバックアップを30日分保管します。`--copias` で別のディスクに保存できます。

**安全性：** オーナーの鍵がネットワークに送信されることはありません。`http` では、それ以外の情報（注文、売上、テーブルやスタッフの鍵）は同じWi-Fi上で読み取られる可能性があります。パスワード付きのネットワークかhttpsをお使いください。バックアップは暗号化されません。

## License

[AGPL-3.0-or-later](LICENSE). If you change it and offer it to people over a network, you must offer them your changed source code too.

This license covers this repository only, not the other parts of MONAD.
