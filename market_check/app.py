from html import escape
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st
from backend.service import load_snapshot, update_snapshot
from backend.settings import GROUPS
import configfrontend as frontend_config
from configfrontend import etf_descriptions, group_display_names

# Allow startup with an older deployed config; use symbols until labels are available.
ticker_display_names = getattr(frontend_config, "ticker_display_names", {})
import traceback
from backend.monthly import completed_session

try:
    print("CALENDAR_DIAG", completed_session(), flush=True)
except Exception:
    traceback.print_exc()
from market_watchlist_ui import render_watchlist, _market_table, TABLE_CSS
from etf_ui import render_etf_detail
from configfrontend import sector_etfs, industry_etfs

st.set_page_config(page_title="Market Check", page_icon="📊", layout="wide")
st.title("Market Check")
st.caption("Rychlý přehled indexů, sektorů a makra · Yahoo Finance")
with st.container(key="watchlist_section"):
    render_watchlist()
# Keep the market iframe in a stable layout during the browser-store handshake.
if "watch_state" not in st.session_state:
    st.stop()
heading, refresh = st.columns([3, 1])
heading.subheader("Přehled trhu")
refresh_requested = refresh.button("Aktualizovat data", type="primary", use_container_width=True)
try:
    snapshot = load_snapshot()
except (ValueError, OSError, KeyError) as exc:
    snapshot = None
    st.warning(f"Uložená data nelze načíst: {exc}")

if refresh_requested:
    try:
        with st.spinner("Stahuji data z Yahoo…"):
            snapshot = update_snapshot(GROUPS)
        st.success("Aktualizace dokončena")
    except Exception as exc:
        st.error(f"Aktualizace se nezdařila: {exc}")

if snapshot is None:
    st.info("Pro první načtení klikni na Aktualizovat data.")
    st.stop()

table, updated = snapshot
stamp = datetime.fromisoformat(updated).astimezone(ZoneInfo("Europe/Prague"))
st.caption(f"Poslední stažení: {stamp:%d.%m.%Y %H:%M %Z}")
st.caption("Skupiny lze jednotlivě sbalit. Přehled používá uložená data; rozbalení nic nestahuje.")


def color_change(value):
    if pd.isna(value) or value == 0:
        return ""
    return "color: #4ade80" if value > 0 else "color: #fb7185"

def ticker_with_tooltip(ticker):
    if ticker in ticker_display_names:
        title = escape(f"{ticker} · {etf_descriptions.get(ticker, '')}", quote=True)
        return f'<span title="{title}" style="cursor: help">{escape(ticker_display_names[ticker])}</span>'
    label = escape(str(ticker))
    description = etf_descriptions.get(ticker)
    if description is None:
        return label
    if ticker in sector_etfs or ticker in industry_etfs:
        return (f'<button type="button" data-open="{label}" title="{escape(description, quote=True)}" '
                f'aria-label="Zobrazit složení {label}" style="font:inherit;color:inherit;cursor:pointer;'
                f'background:none;border:0;padding:0;text-decoration:underline">{label}</button>')
    return f'<span title="{escape(description, quote=True)}" style="cursor: help">{label}</span>'


def render_market_group(group, group_index):
    # The heading replaces the repeated group column, leaving more room for prices.
    columns = ["Ticker", "1D %", "3D %", "5D %", "Poslední cena", "Datum dat", "Stav"]
    shown = table.loc[table["Skupina"] == group, columns].copy()
    if shown.empty:
        st.caption("Pro tuto skupinu nejsou uložená data.")
        return
    for column in ("Poslední cena", "1D %", "3D %", "5D %"):
        shown[column] = pd.to_numeric(shown[column], errors="coerce")
    with st.popover("⇅ Řazení"):
        sort_column = st.selectbox(
            "Řadit podle", ["Původní pořadí", *columns], key=f"market_sort_{group_index}"
        )
        sort_direction = st.selectbox(
            "Směr řazení", ["Vzestupně", "Sestupně"], key=f"market_direction_{group_index}",
            disabled=sort_column == "Původní pořadí",
        )
    if sort_column != "Původní pořadí":
        shown = shown.sort_values(sort_column, ascending=sort_direction == "Vzestupně",
                                 na_position="last", kind="stable")
    styled = (
        shown.style.map(color_change, subset=["1D %", "3D %", "5D %"])
        .format({"Ticker": ticker_with_tooltip, "Poslední cena": "{:.4f}",
                 **{f"{n}D %": "{:.2f} %" for n in (1, 3, 5)}}, escape="html", na_rep="")
        .hide(axis="index").set_table_attributes('class="market-table"')
    )
    event = _market_table(
        html=TABLE_CSS + '<div class="market-table-scroll">' + styled.to_html() + '</div>',
        key=f"market_table_{group_index}", default=None,
        scroll_to=({"anchor": "etf-holdings-detail", "token": st.session_state.get("etf_scroll_request")}
                   if st.session_state.get("selected_etf") and st.session_state.get("etf_scroll_request")
                   and st.session_state.get("etf_scroll_group") == group else None),
    )
    # Every iframe retains its last event; consume each independently across reruns.
    event_key = f"market_open_event_{group_index}"
    if isinstance(event, dict) and event.get("event_id") != st.session_state.get(event_key):
        st.session_state[event_key] = event.get("event_id")
        symbol = event.get("ticker")
        if event.get("action") == "open" and symbol in GROUPS[group] and symbol in sector_etfs + industry_etfs:
            st.session_state.selected_etf = symbol
            st.session_state.etf_scroll_group = group
            st.session_state.etf_scroll_request = event["event_id"] if event.get("mobile") else None
            st.rerun()


for group_index, group in enumerate(GROUPS):
    with st.expander(group_display_names.get(group, group), expanded=True):
        render_market_group(group, group_index)

# Keep one selected ETF detail below every market group.
render_etf_detail()
if (table["Stav"] != "OK").any():
    st.warning("Některá data chybí nebo jsou starší. Zkontroluj sloupce Datum dat a Stav.")
st.caption("Cena = poslední dostupné denní Close. Během seance může být průběžná. "
           "Změna = (poslední Close / Close před N obchodními svíčkami − 1) × 100. "
           "Jde o cenovou změnu bez dividendové úpravy; 5D není kalendářní týden.")
st.caption("Výnosy dluhopisů jsou hodnoty Yahoo; jejich změny zde znamenají relativní %, nikoli bazické body. "
           "Jednotky se mezi ETF, indexy, měnami a komoditami liší.")
