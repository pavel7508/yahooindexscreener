"""Button-triggered temporary relative strength watchlist."""
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path
from uuid import uuid4
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from backend.holdings import source_url
from backend.monthly import completed_session
from backend.scanner import screen
from backend.watchlist import MAX_ITEMS
from configfrontend import sector_etfs, industry_etfs, market_etfs
from etf_ui import holdings_data
from market_watchlist_ui import catalog_data, quote_data, set_active_tickers, TABLE_CSS

_scanner_table = components.declare_component(
    "marketcheck_scanner_table", path=str(Path(__file__).parent / "components" / "watch_table"))
COLUMNS = ["Ticker", "RS (p. b.)", "1D %", "3D %", "5D %", "1M %", "Poslední cena", "Datum dat"]


def run_scan(threshold, positive_3d):
    session = completed_session()
    benchmark = quote_data("^NDX", session)
    screen([], benchmark, threshold, positive_3d)
    etfs = [ticker for ticker in dict.fromkeys(sector_etfs + industry_etfs + market_etfs) if source_url(ticker)]
    def holdings(ticker):
        try:
            return ticker, holdings_data(ticker), None
        except Exception as exc:
            return ticker, None, str(exc) or "Složení není dostupné"
    positions, failed = {}, []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for ticker, result, error in pool.map(holdings, etfs):
            if result is None:
                failed.append(ticker)
                continue
            for position in result["rows"]:
                positions.setdefault(position["Ticker"], position)
    instruments = {item["ticker"]: item for item in catalog_data()[0]}
    # Deduplicate by provider symbol as well as by exchange ticker.
    unique = {}
    for ticker, position in positions.items():
        provider = instruments.get(ticker, {}).get("provider_symbol", ticker.replace(".", "-"))
        unique.setdefault(provider, position)
    def price(item):
        provider, position = item
        try:
            row = dict(quote_data(provider, session))
        except Exception:
            row = {"1D %": None, "Datum dat": session}
        return {**row, "Ticker": position["Ticker"], "Název": position["Název"]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(price, unique.items()))
    candidates, skipped = screen(rows, benchmark, threshold, positive_3d)
    return {"rows": candidates, "session": session, "benchmark": benchmark["1D %"], "benchmark_row": benchmark,
            "etfs": len(etfs) - len(failed), "total_etfs": len(etfs), "failed": failed,
            "unique": len(unique), "skipped": skipped, "threshold": threshold,
            "positive_3d": positive_3d, "token": uuid4().hex}


def render_scanner():
    with st.expander("Relative Strength Scanner", expanded=False):
        st.caption("Top 25 pozic všech podporovaných ETF · benchmark Nasdaq 100 (^NDX) · dokončené seance")
        with st.form("relative_strength_form"):
            threshold = st.slider("Minimální rozdíl vůči Nasdaq 100 (procentní body)",
                                  min_value=1.0, max_value=15.0, value=5.0, step=0.5)
            positive_3d = st.checkbox("Pouze akcie s pozitivní 3D performance")
            submitted = st.form_submit_button("Spustit screening")
        if submitted:
            try:
                with st.spinner("Zpracovávám ETF a porovnávám dokončené seance…"):
                    result = run_scan(threshold, positive_3d)
                st.session_state.rs_result = result
                st.session_state.pop("rs_error", None)
            except Exception as exc:
                st.session_state.pop("rs_result", None)
                st.session_state.rs_error = str(exc)
        if st.session_state.get("rs_error"):
            st.error(f"Screening se nezdařil: {st.session_state.rs_error}")
        result = st.session_state.get("rs_result")
        if result is None:
            return
        benchmark = result.get("benchmark_row", {"1D %": result["benchmark"]})
        cards = []
        for period in ("1D", "3D", "5D", "1M"):
            value = benchmark.get(f"{period} %")
            label = "—" if value is None or pd.isna(value) else f"{value:+.2f} %"
            color = "inherit" if value is None or pd.isna(value) or value == 0 else "#4ade80" if value > 0 else "#fb7185"
            cards.append(f'<div><strong>{period}</strong><div style="color:{color}">{label}</div></div>')
        st.markdown("**Nasdaq 100 · performance benchmarku**")
        st.html('<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px">'
                + "".join(cards) + '</div>')
        st.caption(f"Seance: {result['session']} · Nasdaq 100: {result['benchmark']:+.2f} % · "
                   f"RS ≥ {result['threshold']:.1f} p. b." + (" · 3D > 0" if result['positive_3d'] else ""))
        st.caption(f"Zpracovaná ETF: {result['etfs']}/{result['total_etfs']} · "
                   f"Unikátní tickery: {result['unique']} · Vynechané instrumenty: {result['skipped']} · "
                   f"Kandidáti: {len(result['rows'])}")
        if result["failed"]:
            st.warning("Nedostupná ETF: " + ", ".join(result["failed"]))
        if not result["rows"]:
            st.info("Žádná akcie nesplňuje zadané podmínky.")
            return
        state = st.session_state.get("watch_state", {})
        current = next((item for item in state.get("watchlists", []) if item["id"] == state.get("active_id")), None)
        tickers = current["tickers"] if current else []
        instruments = {item["ticker"] for item in catalog_data()[0]}
        if current:
            st.caption(f"Přidávat do watchlistu: {current['name']}")
        else:
            st.caption("Pro přidávání tickerů nejprve vytvoř vlastní watchlist.")
        names = {row["Ticker"]: row["Název"] for row in result["rows"]}
        def ticker_html(ticker):
            label = escape(ticker, quote=True)
            if ticker in tickers:
                action = '<span title="Již ve watchlistu">✓</span> '
            elif current and ticker in instruments and len(tickers) < MAX_ITEMS:
                action = f'<button type="button" class="remove-ticker" data-add="{label}" title="Přidat {label} do watchlistu">＋</button>'
            else:
                action = '<span title="Přidání nyní není dostupné">—</span> '
            return action + f'<span title="{escape(names[ticker], quote=True)}">{label}</span>'
        def color(value):
            return "" if pd.isna(value) or value == 0 else "color: #4ade80" if value > 0 else "color: #fb7185"
        frame = pd.DataFrame(result["rows"]).reindex(columns=COLUMNS)
        styled = (frame.style.map(color, subset=["1D %", "3D %", "5D %", "1M %"])
                  .format({"Ticker": ticker_html, "RS (p. b.)": "{:.2f}", "Poslední cena": "{:.2f}",
                           **{key: "{:.2f} %" for key in ("1D %", "3D %", "5D %", "1M %")}},
                          escape="html", na_rep="—")
                  .hide(axis="index").set_table_attributes('class="market-table"'))
        context = f"{result['token']}:{state.get('active_id')}"
        event = _scanner_table(html=TABLE_CSS + '<div class="market-table-scroll">' + styled.to_html() + '</div>',
                               context=context, key="rs_table", default=None)
        if isinstance(event, dict) and event.get("event_id") != st.session_state.get("rs_add_event"):
            st.session_state.rs_add_event = event.get("event_id")
            ticker = event.get("ticker")
            if (event.get("action") == "add" and event.get("context") == context and current
                    and ticker in names and ticker in instruments and ticker not in tickers and len(tickers) < MAX_ITEMS):
                set_active_tickers([*tickers, ticker])
                st.rerun()
