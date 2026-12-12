"""Versioned per-browser watchlists and equal-weight performance."""
from copy import deepcopy
from uuid import uuid4
import math
import re
import pandas as pd
from backend.watchlist import clean_watchlist


def normalize_state(value):
    if isinstance(value, list):
        return {"version": 2, "active_id": "main", "watchlists": [
            {"id": "main", "name": "Můj watchlist", "tickers": clean_watchlist(value)}]}
    if not isinstance(value, dict) or value.get("version") != 2 or not isinstance(value.get("watchlists"), list):
        return normalize_state([])
    lists = []
    seen = set()
    for item in value["watchlists"]:
        if not isinstance(item, dict):
            continue
        key = item.get("id")
        name = item.get("name")
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key)
                or key in seen or not isinstance(name, str) or not name.strip()):
            continue
        lists.append({"id": key, "name": name.strip()[:60], "tickers": clean_watchlist(item.get("tickers"))})
        seen.add(key)
    active = value.get("active_id")
    return {"version": 2, "active_id": active if isinstance(active, str) and active in seen else lists[0]["id"] if lists else None,
            "watchlists": lists}


def active_watchlist(state):
    return next((item for item in state["watchlists"] if item["id"] == state["active_id"]), None)


def validate_name(state, name, exclude_id=None):
    name = name.strip()
    if not name or len(name) > 60:
        raise ValueError("Název musí mít 1 až 60 znaků.")
    if any(item["id"] != exclude_id and item["name"].casefold() == name.casefold() for item in state["watchlists"]):
        raise ValueError("Watchlist s tímto názvem už existuje.")
    return name


def create_watchlist(state, name):
    name = validate_name(state, name)
    result = deepcopy(state)
    key = uuid4().hex
    result["watchlists"].append({"id": key, "name": name, "tickers": []})
    result["active_id"] = key
    return result


def rename_watchlist(state, name):
    current = active_watchlist(state)
    if current is None:
        raise ValueError("Nejprve vytvoř watchlist.")
    name = validate_name(state, name, current["id"])
    result = deepcopy(state)
    active_watchlist(result)["name"] = name
    return result


def delete_watchlist(state):
    result = deepcopy(state)
    result["watchlists"] = [item for item in result["watchlists"] if item["id"] != result["active_id"]]
    result["active_id"] = result["watchlists"][0]["id"] if result["watchlists"] else None
    return result


def equal_weight_summary(frame):
    result = {}
    for days, column in ((1, "1D %"), (3, "3D %"), (5, "5D %"), (21, "1M %")):
        values = pd.to_numeric(frame.get(column, pd.Series(dtype=float)), errors="coerce")
        values = values[values.map(lambda value: pd.notna(value) and math.isfinite(value))]
        result[days] = {"value": float(values.mean()) if not values.empty else None,
                        "count": len(values), "total": len(frame)}
    return result
