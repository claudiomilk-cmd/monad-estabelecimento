# MONAD Establishment 🦉

The core of a management system for small businesses, starting with restaurants. Part of [MONAD](https://monadlabs.org).

**Status: under construction.** It does not process payments, issue tax receipts or manage user accounts. Try it, but do not rely on it alone to run a real business yet.

| File | What it does |
|---|---|
| `casa.py` | One shop: menu, orders, append-only stock ledger, recipe costs, margin, low-stock warnings |
| `codigos.py` | Barcodes: EAN-8, EAN-13, UPC-A, GTIN-14 and common GS1-128 fields (expiry, lot, weight) |
| `pesquisa.py` | Looks a barcode up in the Open Food Facts databases and returns a draft for a person to confirm |
| `portas.py` | Flask routes: table QR for customers, staff devices (kitchen, dining room, cashier) and the owner |
| `web/` | The customer menu (pt, en, es, fr, ja) and the staff screen (same languages). Plain HTML and JavaScript, no framework |
| `rede.py` | Several shops: stock across branches, transfers checked on arrival, sales by region |

Money is kept in whole cents and stock in whole units. Tables and staff devices have their own keys, stored only as a hash.
The owner is whoever your application says signed the request: pass that function to `portas(folder, wallet)`. Code comments are in Portuguese.

```bash
pip install -r requirements.txt pytest
pytest
```

Product data comes from [Open Food Facts](https://world.openfoodfacts.org) (ODbL). It can be wrong: always check allergens on the label.

## Em português

O núcleo de um sistema de gestão para pequenos comércios, começando por restaurantes. **Em construção:** não processa pagamentos nem emite nota fiscal.

## License

[AGPL-3.0-or-later](LICENSE). If you change it and offer it to people over a network, you must offer them your changed source code too.

This license covers this repository only, not the other parts of MONAD.
