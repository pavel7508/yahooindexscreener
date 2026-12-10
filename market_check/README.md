# Market Check
Samostatný Python projekt pro rychlý přehled instrumentů ze zaslaného configfrontend.py.
Původní GitHub screener se nemění. Obsahuje všech 43 tickerů v pěti skupinách.

## Spuštění (Windows / PyCharm terminál)
Z hlavní složky projektu:

```bat
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```
Při dalších spuštěních s aktivním prostředím stačí poslední příkaz nebo run_windows.bat.
Na Linuxu/macOS aktivuj prostředí příkazem `source .venv/bin/activate`.

## Ovládání
První stažení spustí tlačítko **Aktualizovat data**. Potom se automaticky načítá
`data/snapshot.json`; otevření aplikace, řazení a filtrování nespouští download.
Pro samostatný download nebo Plánovač úloh použij `python main.py`.
Neprováděj současně více aktualizací stejného souboru.

## Struktura
- app.py: Streamlit frontend, skupiny a barevné procentní změny.
- configfrontend.py: seznamy ze zaslaného souboru (odstraněn pouze výpis při importu).
- backend/settings.py: přiřazení skupin.
- backend/service.py: Yahoo download, výpočty a uložení snapshotu.
- main.py: samostatný aktualizační příkaz.
- data/: automaticky vytvořená uložená data.
- .streamlit/config.toml: tmavý motiv.
- tests/test_service.py: kontrola výpočtů a chybějící historie.

## Výpočty a význam cen
Poslední cena je neadjustovaný Close z poslední dostupné denní svíčky Yahoo.
Během otevřeného trhu může tato svíčka obsahovat průběžnou cenu; nejde o garantovanou
živou kotaci ani pouze o dokončené seance. Datum je uvedeno pro každý instrument.
1D, 3D a 5D používají posledních 1, 3 a 5 dostupných obchodních intervalů:
`(Close[-1] / Close[-N-1] - 1) * 100`.
Pro 5D je potřeba alespoň šest cen. Svátky a víkendy se nepočítají.
Chybějící hodnoty se zobrazí prázdné. Při částečném výpadku zůstane starší uložený
řádek označený ve sloupci Stav. Při celkovém výpadku zůstane původní soubor.
Čas aktualizace označuje stažení, nikoli čas posledního obchodu.

Procenta nejsou celkový výnos s dividendami. U dluhopisových výnosů jde o relativní
procentní změnu, nikoli změnu v bazických bodech. Různé instrumenty mají různé jednotky.
Data poskytuje Yahoo prostřednictvím neoficiální knihovny yfinance a mohou mít zpoždění.

## Testy
`python -m unittest discover -s tests -v`

## Vlastní přehled (1.1)

Nad přehledem trhu je vyhledávání podle tickeru i názvu společnosti. Vyber výsledek
z nabídky a potvrď **Přidat**. Vlastní tabulka ukazuje 1D, 3D a 5D změny podle stejného
výpočtu jako hlavní přehled. Řádky lze řadit a jednotlivé tickery odebrat ikonou koše vedle tickeru.

Každý watchlist může obsahovat až 100 tickerů. Watchlisty se ukládají do `localStorage` prohlížeče pomocí lokální Streamlit
komponenty. Na jiném zařízení/prohlížeči jsou watchlisty samostatné; smazání dat webu je
odstraní. Při zakázaném úložišti zůstává seznam pouze v aktuální relaci a aplikace
zobrazí upozornění. Seznam uživatele se neukládá do společného souboru na serveru.

Katalog Nasdaq a NYSE (včetně NYSE Arca a American) pochází z oficiálních souborů
[Nasdaq Trader](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs).
Obnovuje se při používání aplikace po 24 hodinách. Kontrola diskové cache běží
nejvýše jednou za hodinu; tlačítko **Obnovit katalog** tuto kontrolu zopakuje ihned.
Při výpadku zdroje se použije předchozí katalog a zobrazí se upozornění.
Disková cache je `data/instruments.json` a není určena ke commitování.

Katalog rozlišuje `ticker`, `name`, `exchange` a `provider_symbol`. Třídy akcií jako
`BRK.B` mají pro Yahoo symbol `BRK-B`. Testovací instrumenty a složité suffixy
preferenčních akcií či jednotek, pro které nemáme spolehlivé mapování, se nenabízejí.
Platný výběr z katalogu nezaručuje dostupnost cen u Yahoo.

Ceny mají sdílenou paměťovou cache 15 minut pro každý symbol. Tlačítko
**Aktualizovat vlastní přehled** vyprázdní cache pouze vybraných instrumentů.
Neúspěšná načtení mají stav ve sloupci Stav; pokud v relaci existuje starší úspěšná
hodnota, zůstane viditelná a jasně označená. Ticker vyřazený z katalogu se ze seznamu
sám nesmaže. Pro funkci je potřebný přístup k Nasdaq Trader a Yahoo Finance.

## Detail sektorových a oborových ETF

Kliknutí na podtržený ticker v přehledu trhu otevře jediný panel **Top 25 pozic**.
Výběr dalšího ETF stávající panel nahradí; tlačítko **Zavřít detail** jej skryje.
Detail zobrazuje původní váhy v ETF, datum složení, součet zobrazených vah a stejné
1D/3D/5D cenové změny jako zbytek aplikace. Pozice lze řadit a pomocí **＋** přidat
do právě aktivního watchlistu. Již přidané pozice v tomto watchlistu mají **✓**. Přidávání je dostupné pro
instrumenty v katalogu a respektuje limit watchlistu.

Složení se načítá až po kliknutí z exportů správců (State Street, iShares, VanEck,
Amplify); úspěšné načtení se cachuje 24 hodin. Neúspěšné pokusy se necachují. Při nedostupném zdroji nebo neplatném souboru se
zobrazí **Složení ETF není dostupné.** Bez náhradních datových zdrojů.
Pro čtení excelových exportů je v `requirements.txt` přidaný `openpyxl`.

Pokud chybí knihovna `openpyxl`, detail zobrazí samostatnou chybu s příkazem pro aktualizaci závislostí, nikoli hlášku o nedostupném zdroji.

## Více watchlistů

Názvy seznamů jsou v horizontálních záložkách, na mobilu lze řadu posouvat.
Nabídka **Spravovat watchlisty** obsahuje vytvoření, přejmenování a smazání aktivního
seznamu. Název má 1–60 znaků a musí být jedinečný bez ohledu na velikost písmen.
Smazání vyžaduje zaškrtnutí potvrzení; lze smazat i poslední seznam a později založit nový.
Přidávání z vyhledávání a z detailu ETF i odebírání košem mění pouze aktivní watchlist.

Původní `marketcheck.watchlist.v1` se automaticky převede na „Můj watchlist“.
Nové úložiště `marketcheck.watchlists.v2` obsahuje verzi, stabilní ID každého seznamu,
názvy, tickery a `active_id`. Původní záznam zůstává jako záloha, ale po migraci se
již nečte, ani když uživatel smaže všechny nové seznamy. Poslední aktivní záložka
se obnovuje i po znovuotevření stránky. Ukládají se pouze seznamy; cache cen zůstává
společná podle symbolu a přepnutí seznamu ji nevyprazdňuje.

Souhrn nad tabulkou uvádí aritmetický průměr 1D/3D/5D změn aktuálních tickerů.
Každé období nezávisle vynechává chybějící a nekonečné hodnoty, nuly zahrnuje a
zobrazuje počet použitých tickerů z celkového počtu. Bez použitelných hodnot je
výsledek „—“. Přidání nebo odebrání tickeru souhrn přepočítá. Jde o výkonnost
aktuálního složení se stejnou váhou, nikoli výnos portfolia od jeho založení.
Pokud ceny mají různá data, aplikace na to u souhrnu upozorní.

Test ukládání a migrace: `node market_check/tests/test_browser_store.js` z hlavní složky projektu.
