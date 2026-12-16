"""Personal dashboard, with a per-browser watchlist and shared quote cache."""
from collections import OrderedDict
from threading import RLock
from datetime import datetime
from html import escape
from inspect import signature
from pathlib import Path
from uuid import uuid4
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from backend.catalog import load_catalog
from backend.watchlists import (normalize_state, active_watchlist, create_watchlist,
                               rename_watchlist, delete_watchlist, equal_weight_summary)
from backend.watchlist import COLUMNS, MAX_ITEMS, clean_watchlist, download_quote, missing_row
from backend.monthly import completed_session, load_monthly
from backend.service import check_freshness, expected_session

WATCHLIST_COLUMNS = [*COLUMNS[:4], "1M %", *COLUMNS[4:]]

_browser_store = components.declare_component(
    "marketcheck_browser_store", path=str(Path(__file__).parent / "components" / "browser_store")
)

_watch_table = components.declare_component(
    "marketcheck_watch_table", path=str(Path(__file__).parent / "components" / "watch_table")
)
# Distinct component identities keep iframes stable when a list gains/loses its first row.
_watch_tabs = components.declare_component(
    "marketcheck_watch_tabs", path=str(Path(__file__).parent / "components" / "watch_table")
)
_market_table = components.declare_component(
    "marketcheck_market_table", path=str(Path(__file__).parent / "components" / "watch_table")
)
_etf_table = components.declare_component(
    "marketcheck_etf_table", path=str(Path(__file__).parent / "components" / "watch_table")
)



@st.cache_data(ttl=3600, show_spinner=False)
def catalog_data():
    return load_catalog()


@st.cache_data(ttl=86400, max_entries=2000, show_spinner=False)
def scanner_history(provider_symbol, session):
    import yfinance as yf
    history = yf.download(provider_symbol, period="3mo", interval="1d", group_by="ticker",
                          auto_adjust=False, threads=False, progress=False, timeout=15)
    if history is None or history.empty:
        raise ValueError("Yahoo nevrátilo historii")
    from backend.scanner import closed_quote
    if closed_quote(history, provider_symbol, session)["Poslední cena"] is None:
        raise ValueError("Yahoo zatím nemá cenu pro požadovanou dokončenou seanci")
    return history


class QuoteRetry(RuntimeError):
    def __init__(self, row):
        self.row = row


# Retain last usable quotes across watchlists and ETF panels, including failures.
_last_quotes = OrderedDict()
_quote_lock = RLock()


@st.cache_data(ttl=60, max_entries=2000, show_spinner=False)
def _quote_attempt(provider_symbol, session, expected):
    if session is not None:
        from backend.scanner import closed_quote
        return closed_quote(scanner_history(provider_symbol, session), provider_symbol, session)
    return download_quote(provider_symbol)


@st.cache_data(ttl=900, max_entries=2000, show_spinner=False)
def _quote_cached(provider_symbol, session, expected):
    row = check_freshness(_quote_attempt(provider_symbol, session, expected), expected)
    if pd.isna(row.get("Poslední cena")) or str(row.get("Stav", "")).startswith(("Starší", "Aktuálnost", "Datum ceny")):
        raise QuoteRetry(row)
    return row


def quote_data(provider_symbol, session=None):
    try:
        expected = session or expected_session()
    except Exception:
        expected = ""
    try:
        row = dict(_quote_cached(provider_symbol, session, expected))
    except QuoteRetry as exc:
        row = dict(exc.row)
    if session is not None:
        return row  # Scanner never falls back to another trading session.
    with _quote_lock:
        prior = _last_quotes.get(provider_symbol)
        if prior and (pd.isna(row.get("Poslední cena")) or str(row.get("Datum dat")) < str(prior.get("Datum dat"))):
            row = {**prior, "Stav": "Starší uložená data — poslední stažení selhalo nebo vrátilo starší historii"}
        if not pd.isna(row.get("Poslední cena")):
            _last_quotes[provider_symbol] = dict(row)
            _last_quotes.move_to_end(provider_symbol)
            if len(_last_quotes) > 2000:
                _last_quotes.popitem(last=False)
    return check_freshness(row, expected)


def clear_quote_data(provider_symbol=None):
    if provider_symbol is None:
        _quote_cached.clear()
        _quote_attempt.clear()
    else:
        try:
            expected = expected_session()
        except Exception:
            expected = ""
        _quote_cached.clear(provider_symbol, None, expected)
        _quote_attempt.clear(provider_symbol, None, expected)


quote_data.clear = clear_quote_data


@st.cache_data(ttl=300, max_entries=2000, show_spinner=False)
def monthly_data(provider_symbol, session):
    # Session is part of the key, so an old result cannot hide a new close.
    return load_monthly(provider_symbol, session, downloader=lambda *args, **kwargs: scanner_history(provider_symbol, session))


def render_table(frame, descriptions):
    frame = frame[WATCHLIST_COLUMNS]
    column = st.session_state.get("watch_sort", "Původní pořadí")
    direction = st.session_state.get("watch_direction", "Vzestupně")
    if column != "Původní pořadí":
        frame = frame.sort_values(column, ascending=direction == "Vzestupně", na_position="last", kind="stable")

    def color(value):
        if pd.isna(value) or value == 0:
            return ""
        return "color: #4ade80" if value > 0 else "color: #fb7185"

    def ticker_html(value):
        label = escape(value, quote=True)
        return (
            f'<button type="button" class="remove-ticker" data-remove="{label}" '
            f'title="Odebrat {label}" aria-label="Odebrat {label}">'
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.8" aria-hidden="true">'
            '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7"/>'
            '</svg></button>'
            f'<span title="{escape(descriptions.get(value, value), quote=True)}" style="cursor:help">{label}</span>'
        )

    styled = (frame.style.map(color, subset=["1D %", "3D %", "5D %", "1M %"])
              .format({"Ticker": ticker_html, "Poslední cena": "{:.2f}", "1M %": "{:.2f} %",
                       **{f"{n}D %": "{:.2f} %" for n in (1, 3, 5)}}, escape="html", na_rep="")
              .format({"1M %": "{:.2f} %"}, subset=["1M %"], na_rep="—")
              .hide(axis="index").set_table_attributes('class="market-table"'))
    event = _watch_table(
        html=TABLE_CSS + WATCH_TABLE_CSS + '<div class="market-table-scroll">' + styled.to_html() + '</div>',
        key=f"watch_table_{st.session_state.watch_state['active_id']}", default=None,
        context=st.session_state.watch_state["active_id"],
    )
    if isinstance(event, dict) and event.get("event_id") != st.session_state.get("watch_remove_event"):
        st.session_state.watch_remove_event = event.get("event_id")
        ticker = event.get("ticker")
        if (event.get("action") == "remove" and event.get("context") == st.session_state.watch_state["active_id"]
                and ticker in st.session_state.watch_tickers):
            set_active_tickers([item for item in st.session_state.watch_tickers if item != ticker])
            st.rerun()


def commit_watch_state(state):
    st.session_state.watch_state = normalize_state(state)
    current = active_watchlist(st.session_state.watch_state)
    # Compatibility view for the main app and the ETF detail; canonical data is watch_state.
    st.session_state.watch_tickers = list(current["tickers"]) if current else []


def set_active_tickers(tickers):
    state = normalize_state(st.session_state.watch_state)
    current = active_watchlist(state)
    if current is not None:
        current["tickers"] = clean_watchlist(tickers)
    commit_watch_state(state)


def compact_columns(spec):
    options = {"gap": "small", "vertical_alignment": "center"}
    # The project also supports Streamlit 1.42; scoped CSS supplies nowrap there.
    if "wrap" in signature(st.columns).parameters:
        options["wrap"] = False
    return st.columns(spec, **options)


@st.dialog("Nový watchlist")
def create_watchlist_dialog():
    with st.form("watch_create", clear_on_submit=True):
        name = st.text_input("Název nového watchlistu", max_chars=60)
        if st.form_submit_button("Vytvořit watchlist"):
            try:
                commit_watch_state(create_watchlist(st.session_state.watch_state, name))
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))



@st.dialog("Správa watchlistu")
def manage_watchlist_dialog():
    state = st.session_state.watch_state
    current = active_watchlist(state)
    if current:
        st.markdown(f"**{escape(current['name'])}**")
        with st.form(f"watch_rename_{current['id']}"):
            name = st.text_input("Nový název watchlistu", value=current["name"], max_chars=60)
            if st.form_submit_button("Přejmenovat watchlist"):
                try:
                    commit_watch_state(rename_watchlist(state, name))
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
        with st.form(f"watch_delete_{current['id']}"):
            confirmed = st.checkbox(f"Potvrzuji smazání watchlistu „{current['name']}“ včetně jeho tickerů")
            if st.form_submit_button("Smazat watchlist"):
                if confirmed:
                    commit_watch_state(delete_watchlist(state))
                    st.rerun()
                else:
                    st.warning("Pro smazání nejprve zaškrtni potvrzení.")


@st.dialog("Řazení watchlistu")
def sort_watchlist_dialog():
    options = ["Původní pořadí", *WATCHLIST_COLUMNS]
    current = st.session_state.get("watch_sort", options[0])
    directions = ["Vzestupně", "Sestupně"]
    direction = st.session_state.get("watch_direction", directions[0])
    with st.form("watch_sort_form"):
        column = st.selectbox("Řadit podle", options, index=options.index(current), key="watch_sort_input")
        selected_direction = st.selectbox("Směr řazení", directions, index=directions.index(direction),
                                          key="watch_direction_input")
        if st.form_submit_button("Použít řazení"):
            st.session_state.watch_sort = column
            st.session_state.watch_direction = selected_direction
            st.rerun()


def render_watchlist_controls():
    state = st.session_state.watch_state
    current = active_watchlist(state)
    buttons = "".join(
        f'<button type="button" role="tab" data-select="{item["id"]}" '
        f'aria-selected="{str(item["id"] == state["active_id"]).lower()}" '
        f'tabindex="{0 if item["id"] == state["active_id"] else -1}">{escape(item["name"])}</button>'
        for item in state["watchlists"]
    )
    with st.container(key="watchlist_header"):
        tabs, add, settings = compact_columns([10, 1, 1])
        with tabs:
            if buttons:
                event = _watch_tabs(html=TAB_CSS + '<div role="tablist" aria-label="Watchlisty">' + buttons + '</div>',
                                     key="watch_tabs", default=None)
                if isinstance(event, dict) and event.get("event_id") != st.session_state.get("watch_select_event"):
                    st.session_state.watch_select_event = event.get("event_id")
                    if event.get("action") == "select" and any(item["id"] == event.get("ticker") for item in state["watchlists"]):
                        state = normalize_state(state)
                        state["active_id"] = event["ticker"]
                        commit_watch_state(state)
                        st.rerun()
            else:
                st.caption("Žádný watchlist")
        if add.button("+", key="watch_create_open", help="Vytvořit nový watchlist", use_container_width=True):
            create_watchlist_dialog()
        if settings.button("⚙", key="watch_manage_open", help="Spravovat aktivní watchlist",
                           disabled=current is None, use_container_width=True):
            manage_watchlist_dialog()
    return current


def render_summary(frame):
    cards = []
    for days, result in equal_weight_summary(frame).items():
        value = result["value"]
        label = "—" if value is None else f"{value:+.2f} %"
        color = "inherit" if value is None or value == 0 else "#4ade80" if value > 0 else "#fb7185"
        period = "1M" if days == 21 else f"{days}D"
        cards.append(f'<div><strong>{period}</strong><div style="font-size:1.1rem;color:{color}">{label}</div>'
                     f'<small>{result["count"]} z {result["total"]} tickerů</small></div>')
    st.html('<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:4px;margin:2px 0">'
            + "".join(cards) + '</div>')


def render_watchlist_details(frame, updated, item_count, catalog_warning, storage_error):
    dates = frame["Datum dat"].dropna() if "Datum dat" in frame else pd.Series(dtype=str)
    if dates.nunique() > 1:
        st.warning("Souhrn kombinuje ceny s různými daty. Zkontroluj Datum dat a Stav.")
    elif not dates.empty:
        st.caption(f"Datum cen v souhrnu: {dates.iloc[0]}")

    if not frame.empty and "Datum 1M" in frame:
        monthly_dates = sorted(frame["Datum 1M"].dropna().unique())
        if monthly_dates:
            date_label = monthly_dates[0] if len(monthly_dates) == 1 else " / ".join(monthly_dates)
            st.caption(f"1M · dokončené seance k {date_label} · 21 obchodních dnů")
        unavailable = frame.loc[frame["Stav 1M"] != "OK"]
        if not unavailable.empty:
            detail = "; ".join(f"{row['Ticker']}: {row['Stav 1M']}" for _, row in unavailable.iterrows())
            st.caption(f"1M — {detail}")

    if not frame.empty and (frame["Stav"] != "OK").any():
        st.warning("Některé instrumenty nemají úplná nebo aktuální data. Podrobnosti jsou ve sloupci Stav.")
    if catalog_warning:
        st.warning(catalog_warning)
    if storage_error:
        st.warning(storage_error)
    with st.expander("Podrobnosti"):
        st.caption("Průměr změn aktuálních tickerů se stejnou váhou. Chybějící hodnoty se nezapočítávají; nejde o výnos portfolia od založení.")
        st.caption("Watchlisty a aktivní záložka se ukládají v tomto prohlížeči. Cache cen 15 minut je společná pro všechny seznamy.")
        st.caption("1M = změna Close za 21 obchodních dnů z dokončených seancí. "
                   "Obnovuje se při prvním zobrazení po dalším uzavření trhu, i po svátcích a zkrácených seancích. "
                   "Denní cache je společná pro všechny watchlisty; tlačítko obnovy cen ji nemaže.")
        if updated is not None:
            st.caption(f"Katalog Nasdaq / NYSE: {datetime.fromtimestamp(updated):%d.%m.%Y %H:%M} · {item_count:,} instrumentů")
        if st.button("Obnovit katalog", key="watch_catalog_refresh"):
            catalog_data.clear()
            st.rerun()


def render_watchlist():
    st.html(COMPACT_CSS)
    st.markdown("**Vlastní přehled**")
    session = st.session_state.setdefault("watch_store_session", uuid4().hex)
    stored = _browser_store(state=st.session_state.get("watch_state"), session=session,
                            key="watch_browser_store", default=None)
    if "watch_state" not in st.session_state:
        if not isinstance(stored, dict) or stored.get("session") != session:
            st.info("Načítám watchlisty z prohlížeče…")
            return
        commit_watch_state(normalize_state(stored.get("state")))
        st.rerun()
    storage_error = stored.get("error") if stored else None
    current = render_watchlist_controls()
    if current is None:
        st.info("Kliknutím na + vytvoř nový watchlist.")
        if storage_error:
            st.warning(storage_error)
        return
    summary_slot = st.container(key="watchlist_summary")
    catalog_warning = None
    updated = None
    try:
        with st.spinner("Načítám katalog instrumentů…"):
            items, updated, catalog_warning = catalog_data()
    except RuntimeError as exc:
        catalog_warning = str(exc)
        items = []
    instruments = {item["ticker"]: item for item in items}
    tickers = st.session_state.watch_tickers
    with st.container(key="watchlist_toolbar"):
        search, add, refresh, sorting = compact_columns([10, 1, 1, 1])
        choice = search.selectbox(
            "Vyhledej ticker nebo název společnosti", list(instruments), index=None,
            placeholder="Vyhledat ticker…", key="watch_search", label_visibility="collapsed",
            format_func=lambda ticker: f"{ticker} — {instruments[ticker]['name']} · {instruments[ticker]['exchange']}",
        )
        if add.button("＋", key="watch_add", help="Přidat ticker", use_container_width=True,
                      disabled=choice is None or len(tickers) >= MAX_ITEMS):
            if choice in tickers:
                st.info("Tento ticker už v přehledu je.")
            else:
                set_active_tickers([*tickers, choice])
                st.rerun()
        refresh_prices = refresh.button("↻", key="watch_refresh", help="Aktualizovat ceny",
                                        use_container_width=True, disabled=not tickers)
        if sorting.button("⇅", key="watch_sort_open", help="Řazení tabulky", use_container_width=True):
            sort_watchlist_dialog()
    if len(tickers) >= MAX_ITEMS:
        st.info(f"Přehled může obsahovat nejvýše {MAX_ITEMS} tickerů.")
    if not tickers:
        frame = pd.DataFrame(columns=WATCHLIST_COLUMNS)
        with summary_slot:
            render_summary(frame)
        st.caption("Vyber instrument a klikni na ＋.")
        render_watchlist_details(frame, updated, len(items), catalog_warning, storage_error)
        return
    if refresh_prices:
        for ticker in tickers:
            if ticker in instruments:
                quote_data.clear(instruments[ticker]["provider_symbol"])
    previous_rows = st.session_state.setdefault("watch_rows", {})
    rows = []
    try:
        monthly_session = completed_session()
    except Exception:
        monthly_session = None
    with st.spinner("Načítám ceny vlastního přehledu…"):
        for ticker in tickers:
            instrument = instruments.get(ticker)
            if instrument is None:
                row = missing_row(ticker, "Ticker není v dostupném katalogu")
            else:
                row = dict(quote_data(instrument["provider_symbol"]))
                row["Ticker"] = ticker
            if pd.isna(row["Poslední cena"]) and ticker in previous_rows:
                row = {**previous_rows[ticker], "Stav": "Starší uložená data – " + row["Stav"]}
            elif not pd.isna(row["Poslední cena"]):
                previous_rows[ticker] = dict(row)
            if instrument is not None and monthly_session is not None:
                row.update(monthly_data(instrument["provider_symbol"], monthly_session))
            else:
                row.update({"1M %": None, "Datum 1M": None,
                            "Stav 1M": "Ticker není v katalogu" if instrument is None else "Kalendář trhu není dostupný"})
            rows.append(check_freshness(row))
    frame = pd.DataFrame(rows, columns=[*WATCHLIST_COLUMNS, "Datum 1M", "Stav 1M"])
    for column in ("1D %", "3D %", "5D %", "1M %", "Poslední cena"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    descriptions = {ticker: f"{item['name']} · {item['exchange']}" for ticker, item in instruments.items()}
    with summary_slot:
        render_summary(frame)
    render_table(frame, descriptions)
    render_watchlist_details(frame, updated, len(items), catalog_warning, storage_error)


TABLE_CSS = """<style>
    .market-table-scroll {
        width: 100%; max-width: 100%; min-width: 0;
        box-sizing: border-box;
        max-height: 650px; overflow-x: auto; overflow-y: auto;
    }
    .remove-ticker {
        display: inline-flex; align-items: center; justify-content: center;
        vertical-align: middle; width: 28px; height: 28px; margin-right: 4px;
        padding: 0; border: 0; border-radius: 4px; cursor: pointer;
        color: inherit; background: transparent;
    }
    .remove-ticker:hover { color: #fb7185; background: #80808020; }
    .remove-ticker:focus-visible { outline: 2px solid var(--primary-color, #ff4b4b); }
    .market-table { width: 100%; border-collapse: collapse; font-size: 14px; }
    .market-table th, .market-table td {
        padding: 8px 12px; text-align: left; white-space: nowrap;
        border-bottom: 1px solid var(--border-color, #80808040);
    }
    .market-table thead th {
        position: sticky; top: 0;
        background: var(--background-color, #0e1117); z-index: 1;
    }
    @media (max-width: 768px) {
        /* Keep the table's intrinsic width inside its own scroll area. */
        .market-table-scroll {
            contain: inline-size;
            -webkit-overflow-scrolling: touch;
        }
        .market-table { width: max-content; min-width: 100%; }
        .market-table th, .market-table td { padding: 6px 4px; }
    }
    </style>"""


TAB_CSS = """<style>
[role="tablist"] { display:flex; gap:4px; overflow-x:auto; width:100%; max-width:100%;
    box-sizing:border-box; padding:2px 0 6px; white-space:nowrap; }
[role="tab"] { flex:0 0 auto; border:0; border-bottom:3px solid transparent;
    background:transparent; color:inherit; font:inherit; padding:10px 14px; cursor:pointer;
    min-height:44px; touch-action:manipulation; }
[role="tab"][aria-selected="true"] { border-bottom-color:var(--primary-color, #ff4b4b); font-weight:600; }
[role="tab"]:focus-visible { outline:2px solid var(--primary-color, #ff4b4b); outline-offset:-2px; }
</style>"""


WATCH_TABLE_CSS = """<style>
.market-table th, .market-table td { padding:5px 8px; }
@media (max-width:768px) { .market-table th, .market-table td { padding:5px 4px; } }
</style>"""

COMPACT_CSS = """<style>
.st-key-watchlist_section,
.st-key-watchlist_section [data-testid="stVerticalBlock"] { gap:0.25rem !important; }
.st-key-watchlist_section .st-key-watch_browser_store { height:0 !important; min-height:0 !important; padding:0 !important; margin:0 !important; }
.st-key-watchlist_summary [data-testid="stHtml"] { line-height:1.2; }
.st-key-watchlist_summary { min-height:60px; }
.st-key-watchlist_header [data-testid="stHorizontalBlock"],
.st-key-watchlist_toolbar [data-testid="stHorizontalBlock"] { flex-wrap:nowrap; gap:4px; align-items:center; }
.st-key-watchlist_header [data-testid="stColumn"],
.st-key-watchlist_toolbar [data-testid="stColumn"] {
    flex:0 0 44px !important; min-width:44px !important; width:44px !important;
}
.st-key-watchlist_header [data-testid="stColumn"]:first-child,
.st-key-watchlist_toolbar [data-testid="stColumn"]:first-child {
    flex:1 1 0% !important; min-width:0 !important; width:auto !important;
}
.st-key-watchlist_header button, .st-key-watchlist_toolbar button { padding-left:4px; padding-right:4px; }
.st-key-watchlist_summary small { font-size:0.75rem; }
@media (pointer:coarse) {
    .st-key-watchlist_header button, .st-key-watchlist_toolbar button { min-height:44px; }
}
</style>"""
