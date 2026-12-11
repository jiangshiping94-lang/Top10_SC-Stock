"""
Be Smart｜台股半導體前十大：每月市值自動換檔 + 同業估價 + MA 均線趨勢 + 三大法人籌碼 + 2 年雙策略歷史回測
資料來源：FinMind API (https://finmind.github.io/) & TWSE OpenAPI

使用方式：
1. 安裝套件：pip install requests pandas
2. 執行腳本：python fetch_and_calc.py（或在 GitHub Actions 自動執行）
   - 預設每月檢查一次台股半導體族群最新市值，自動替換前十大成分股
   - 如需立即強制重算前十大成分股：python fetch_and_calc.py --force-rebalance
3. 產出檔案：同目錄下的 data.json
"""

import os
import sys
import csv
import json
import datetime
import requests
import pandas as pd

# ---------------------------------------------------------
# 預設台股上市市值前十大半導體公司（API 異常時的保底名單）
# ---------------------------------------------------------
DEFAULT_STOCKS = [
    {"id": "2330", "name": "台積電", "industry": "晶圓代工"},
    {"id": "2454", "name": "聯發科", "industry": "IC 設計"},
    {"id": "3711", "name": "日月光投控", "industry": "封裝測試"},
    {"id": "2303", "name": "聯電", "industry": "晶圓代工"},
    {"id": "2408", "name": "南亞科", "industry": "記憶體"},
    {"id": "3443", "name": "創意", "industry": "ASIC / IP"},
    {"id": "2344", "name": "華邦電", "industry": "記憶體"},
    {"id": "2379", "name": "瑞昱", "industry": "IC 設計"},
    {"id": "3661", "name": "世芯-KY", "industry": "ASIC 設計"},
    {"id": "3034", "name": "聯詠", "industry": "IC 設計"},
]

INDUSTRY_SUB_MAP = {s["id"]: s["industry"] for s in DEFAULT_STOCKS}
INDUSTRY_SUB_MAP.update({
    "2449": "封裝測試",  # 京元電子
    "6415": "IC 設計",   # 矽力*-KY
    "5269": "IC 設計",   # 祥碩
    "2337": "記憶體",    # 旺宏
    "3707": "晶圓代工",  # 漢磊
    "2458": "IC 設計",   # 義隆
    "3035": "ASIC / IP", # 智原
    "6239": "封裝測試",  # 力成
    "2401": "IC 設計",   # 凌陽
    "3532": "矽晶圓",    # 台勝科
})

FINMIND_TOKEN = os.environ.get("FINMIND_TOKEN", "")
API_URL = "https://api.finmindtrade.com/api/v4/data"
TWSE_COMPANY_API = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
TWSE_DAY_ALL_API = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"


def fetch_finmind(dataset: str, stock_id: str = "", start_date: str = "") -> pd.DataFrame:
    """呼叫 FinMind REST API 並回傳 pandas DataFrame。"""
    params = {"dataset": dataset}
    if stock_id:
        params["data_id"] = stock_id
    if start_date:
        params["start_date"] = start_date
    if FINMIND_TOKEN:
        params["token"] = FINMIND_TOKEN

    resp = requests.get(API_URL, params=params, timeout=25)
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("status") != 200 or not payload.get("data"):
        return pd.DataFrame()
    return pd.DataFrame(payload["data"])


def load_previous_data(path: str = "data.json") -> dict:
    """讀取既有 data.json，用於判斷本月是否已執行過市值前十大檢核。"""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def rebalance_top10_semiconductors(today: datetime.date, prev_stocks: list) -> tuple:
    """
    每月檢查一次台股上市半導體族群最新市值，自動排序並取出前 10 大成分股。
    步驟：
    1. 透過 FinMind TaiwanStockInfo 取得所有上市半導體股（4 碼純數字）。
    2. 透過 TWSE OpenAPI 取得各公司實收資本額與最新收盤價，推算即時總市值（億元）。
    3. 依總市值由大到小排序取前 10 名；若 API 異常則安全回退至前次名單或預設名單。
    """
    print("執行每月市值檢核：正在抓取台股上市半導體族群最新市值排行 ...")
    try:
        df_info = fetch_finmind("TaiwanStockInfo")
        if df_info.empty:
            raise ValueError("TaiwanStockInfo 回傳空白")

        semi_df = df_info[
            (df_info.get("type", "") == "twse")
            & (df_info.get("industry_category", "").astype(str).str.contains("半導體", na=False))
        ].copy()
        semi_df = semi_df[semi_df["stock_id"].astype(str).str.fullmatch(r"\d{4}")]
        semi_df = semi_df.drop_duplicates(subset=["stock_id"])
        semi_map = dict(zip(semi_df["stock_id"].astype(str), semi_df["stock_name"].astype(str)))

        if len(semi_map) < 10:
            raise ValueError(f"半導體候選名單不足 ({len(semi_map)} 檔)")

        # 使用 TWSE 官方 OpenAPI 兩支端點即可計算全體上市半導體市值
        comp_resp = requests.get(TWSE_COMPANY_API, timeout=25)
        comp_resp.raise_for_status()
        comp_rows = comp_resp.json()
        capital_map = {}
        for row in comp_rows:
            code = str(row.get("公司代號", "")).strip()
            cap_raw = str(row.get("實收資本額", "0")).replace(",", "").strip()
            try:
                cap_val = float(cap_raw)
                if code in semi_map and cap_val > 0:
                    # 台灣上市股面額多為 10 元（發行股數 ≈ 實收資本額 / 10）
                    capital_map[code] = cap_val / 10.0
            except ValueError:
                continue

        price_resp = requests.get(TWSE_DAY_ALL_API, timeout=25)
        price_resp.raise_for_status()
        price_rows = price_resp.json()
        ranked = []
        for row in price_rows:
            code = str(row.get("Code", "")).strip()
            if code not in semi_map or code not in capital_map:
                continue
            close_raw = str(row.get("ClosingPrice", "")).replace(",", "").strip()
            try:
                close_px = float(close_raw)
                if close_px <= 0:
                    continue
                mkt_cap_twd = close_px * capital_map[code]
                ranked.append({
                    "id": code,
                    "name": semi_map[code],
                    "industry": INDUSTRY_SUB_MAP.get(code, "半導體"),
                    "market_cap_b": round(mkt_cap_twd / 1e8, 1),  # 億元
                })
            except ValueError:
                continue

        ranked.sort(key=lambda x: x["market_cap_b"], reverse=True)
        top10 = ranked[:10]
        if len(top10) < 10:
            raise ValueError(f"成功計算市值家數不足 ({len(top10)} 檔)")

        prev_ids = {s["id"] for s in prev_stocks}
        new_ids = {s["id"] for s in top10}
        added = sorted(new_ids - prev_ids)
        removed = sorted(prev_ids - new_ids)
        if prev_ids and (added or removed):
            print(f"成分股變動偵測 → 新進：{added or '無'}，移出：{removed or '無'}")
        else:
            print("成分股檢核完成：前十大市值名單無變動。")

        return top10, today.strftime("%Y-%m"), "TWSE OpenAPI + FinMind 每月自動檢核"
    except Exception as exc:
        print(f"市值自動檢核改用備援名單（原因：{exc}）")
        fallback = prev_stocks if len(prev_stocks) >= 10 else DEFAULT_STOCKS
        return fallback, today.strftime("%Y-%m"), "備援固定名單"


def _calc_ohlc_ma_series(df_bars: pd.DataFrame, tail_bars: int, date_fmt: str) -> dict:
    """針對單一週期（日/週/月）計算 OHLC、MA5、MA20、MA60、乖離率與成交量（張）。"""
    df = df_bars.copy().reset_index(drop=True)
    df["volume_lots"] = (df["Trading_Volume"].fillna(0) / 1000.0).round(0)
    df["ma5"] = df["close"].rolling(window=5, min_periods=1).mean().round(2)
    df["ma20"] = df["close"].rolling(window=20, min_periods=1).mean().round(2)
    df["ma60"] = df["close"].rolling(window=60, min_periods=1).mean().round(2)

    recent = df.tail(tail_bars)
    latest_close = float(recent["close"].iloc[-1])
    latest_ma5 = float(recent["ma5"].iloc[-1])
    latest_ma20 = float(recent["ma20"].iloc[-1])
    latest_ma60 = float(recent["ma60"].iloc[-1])
    bias_20 = round(((latest_close - latest_ma20) / latest_ma20) * 100.0, 2) if latest_ma20 > 0 else 0.0

    if latest_close > latest_ma5 > latest_ma20 > latest_ma60:
        ma_signal = "多頭排列（強勢）"
    elif latest_close >= latest_ma20 and latest_ma20 >= latest_ma60:
        ma_signal = "多方格局（站穩月季線）"
    elif latest_close >= latest_ma60 and latest_close < latest_ma20:
        ma_signal = "回測季線支撐"
    elif latest_close < latest_ma5 < latest_ma20 < latest_ma60:
        ma_signal = "空頭排列（偏弱）"
    else:
        ma_signal = "均線糾結整理"

    latest_vol = int(recent["volume_lots"].iloc[-1])
    avg_vol_5 = int(round(float(recent["volume_lots"].tail(5).mean())))
    ohlc = [
        [round(float(r["open"]), 2), round(float(r["max"]), 2), round(float(r["min"]), 2), round(float(r["close"]), 2)]
        for _, r in recent.iterrows()
    ]
    dates = [d.strftime(date_fmt) for d in recent["dt"]]

    return {
        "latest_volume_lots": latest_vol,
        "avg_volume_5d": avg_vol_5,
        "latest_ma5": round(latest_ma5, 2),
        "latest_ma20": round(latest_ma20, 2),
        "latest_ma60": round(latest_ma60, 2),
        "bias_20": bias_20,
        "ma_signal": ma_signal,
        "dates": dates,
        "ohlc": ohlc,
        "ma5": recent["ma5"].tolist(),
        "ma20": recent["ma20"].tolist(),
        "ma60": recent["ma60"].tolist(),
        "volumes": [int(v) for v in recent["volume_lots"].tolist()],
    }


def compute_ma_timeframes(df_price: pd.DataFrame) -> dict:
    """一次計算日線（近 60 日）、週線（近 52 週）、月線（近 48 月）的 OHLC、MA5/20/60 與成交量。"""
    df = df_price.copy()
    for col in ("open", "close", "max", "min", "Trading_Volume"):
        df[col] = pd.to_numeric(df.get(col, 0), errors="coerce")
    df["dt"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["dt", "close", "max", "min"]).sort_values("dt")
    df = df[df["close"] > 0].reset_index(drop=True)
    df["open"] = df["open"].where(df["open"] > 0, df["close"])

    daily = _calc_ohlc_ma_series(df, tail_bars=60, date_fmt="%m-%d")

    df["week_period"] = df["dt"].dt.to_period("W-FRI")
    df_w = df.groupby("week_period", sort=True).agg(
        dt=("dt", "last"),
        open=("open", "first"),
        max=("max", "max"),
        min=("min", "min"),
        close=("close", "last"),
        Trading_Volume=("Trading_Volume", "sum"),
    ).reset_index(drop=True)
    weekly = _calc_ohlc_ma_series(df_w, tail_bars=52, date_fmt="%y/%m/%d")

    df["month_period"] = df["dt"].dt.to_period("M")
    df_m = df.groupby("month_period", sort=True).agg(
        dt=("dt", "last"),
        open=("open", "first"),
        max=("max", "max"),
        min=("min", "min"),
        close=("close", "last"),
        Trading_Volume=("Trading_Volume", "sum"),
    ).reset_index(drop=True)
    monthly = _calc_ohlc_ma_series(df_m, tail_bars=48, date_fmt="%Y-%m")

    return {
        "latest_volume_lots": daily["latest_volume_lots"],
        "avg_volume_5d": daily["avg_volume_5d"],
        "latest_ma5": daily["latest_ma5"],
        "latest_ma20": daily["latest_ma20"],
        "latest_ma60": daily["latest_ma60"],
        "bias_20": daily["bias_20"],
        "ma_signal": daily["ma_signal"],
        "timeframes": {
            "daily": daily,
            "weekly": weekly,
            "monthly": monthly,
        },
    }


def compute_institutional_chips(df_inst: pd.DataFrame, tail_days: int = 20) -> dict:
    """整理台股三大法人（外資、投信、自營商）近 20 日買賣超（換算為張數）。"""
    empty_res = {
        "foreign_5d": 0,
        "foreign_20d": 0,
        "trust_5d": 0,
        "trust_20d": 0,
        "dealer_5d": 0,
        "total_5d": 0,
        "foreign_streak": 0,
        "trust_streak": 0,
        "chip_signal": "籌碼資料不足",
        "dates": [],
        "foreign_series": [],
        "trust_series": [],
        "dealer_series": [],
    }
    if df_inst.empty or "name" not in df_inst.columns:
        return empty_res

    df = df_inst.copy()
    df["buy"] = pd.to_numeric(df.get("buy", 0), errors="coerce").fillna(0)
    df["sell"] = pd.to_numeric(df.get("sell", 0), errors="coerce").fillna(0)
    df["net_lots"] = ((df["buy"] - df["sell"]) / 1000.0).round(0)

    def _map_role(n: str) -> str:
        s = str(n)
        if "Foreign" in s:
            return "foreign"
        if "Investment_Trust" in s:
            return "trust"
        return "dealer"

    df["role"] = df["name"].map(_map_role)
    piv = df.pivot_table(index="date", columns="role", values="net_lots", aggfunc="sum", fill_value=0).sort_index()
    for col in ("foreign", "trust", "dealer"):
        if col not in piv.columns:
            piv[col] = 0

    recent = piv.tail(tail_days)
    if recent.empty:
        return empty_res

    def _streak(vals) -> int:
        if not vals:
            return 0
        last = vals[-1]
        if last == 0:
            return 0
        sign = 1 if last > 0 else -1
        cnt = 0
        for v in reversed(vals):
            if (v > 0 and sign > 0) or (v < 0 and sign < 0):
                cnt += 1
            else:
                break
        return cnt * sign

    f_list = [int(v) for v in recent["foreign"].tolist()]
    t_list = [int(v) for v in recent["trust"].tolist()]
    d_list = [int(v) for v in recent["dealer"].tolist()]

    f5 = int(sum(f_list[-5:]))
    f20 = int(sum(f_list))
    t5 = int(sum(t_list[-5:]))
    t20 = int(sum(t_list))
    d5 = int(sum(d_list[-5:]))
    tot5 = f5 + t5 + d5

    if f5 > 0 and t5 > 0:
        chip_signal = "土洋同買（籌碼偏多）"
    elif f5 < 0 and t5 < 0:
        chip_signal = "法人同步調節（偏空）"
    elif t5 > 0 and f5 <= 0:
        chip_signal = "投信作帳承接"
    elif f5 > 0 and t5 <= 0:
        chip_signal = "外資偏多回補"
    else:
        chip_signal = "法人觀望分歧"

    return {
        "foreign_5d": f5,
        "foreign_20d": f20,
        "trust_5d": t5,
        "trust_20d": t20,
        "dealer_5d": d5,
        "total_5d": tot5,
        "foreign_streak": _streak(f_list),
        "trust_streak": _streak(t_list),
        "chip_signal": chip_signal,
        "dates": [str(d)[5:] for d in recent.index.tolist()],
        "foreign_series": f_list,
        "trust_series": t_list,
        "dealer_series": d_list,
    }


def build_adjusted_price_series(df_price: pd.DataFrame, df_div: pd.DataFrame = None) -> tuple:
    """
    依歷次除息（現金股利）與除權（股票股利）計算「還原權息收盤價（adj_close）」：
    - 除息日之前的所有歷史收盤價乘以 (P_prev - 現金股利) / P_prev
    - 除權日之前的所有歷史收盤價乘以 1 / (1 + 股票股利元數 / 10)
    讓 MA20 趨勢策略、MA20 下跌才買策略與買進持有皆在同一個「含息含權總報酬」基準上比較，
    並消除除權息當天跳空缺口造成的假跌破賣出訊號。
    """
    df = df_price.copy()
    df["close"] = pd.to_numeric(df.get("close", 0), errors="coerce")
    df["dt"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["dt", "close"]).sort_values("dt")
    df = df[df["close"] > 0].reset_index(drop=True)
    df["adj_factor"] = 1.0
    events_applied = 0

    if df_div is not None and not df_div.empty and not df.empty:
        div = df_div.copy()
        for col in ("CashEarningsDistribution", "CashStatutorySurplus", "StockEarningsDistribution", "StockStatutorySurplus"):
            if col not in div.columns:
                div[col] = 0.0
            div[col] = pd.to_numeric(div[col], errors="coerce").fillna(0.0)
        div["cash_total"] = div["CashEarningsDistribution"] + div["CashStatutorySurplus"]
        div["stock_total"] = div["StockEarningsDistribution"] + div["StockStatutorySurplus"]

        min_dt, max_dt = df["dt"].iloc[0], df["dt"].iloc[-1]

        # 1) 現金股利還原（除息）
        if "CashExDividendTradingDate" in div.columns:
            cash_rows = div[div["cash_total"] > 0].copy()
            cash_rows["ex_dt"] = pd.to_datetime(cash_rows["CashExDividendTradingDate"], errors="coerce")
            for _, r in cash_rows.dropna(subset=["ex_dt"]).iterrows():
                ex_dt = r["ex_dt"]
                if ex_dt <= min_dt or ex_dt > max_dt:
                    continue
                prior = df[df["dt"] < ex_dt]
                if prior.empty:
                    continue
                prev_close = float(prior["close"].iloc[-1])
                cash_val = float(r["cash_total"])
                if prev_close > cash_val > 0:
                    ratio = (prev_close - cash_val) / prev_close
                    if 0.1 < ratio < 1.0:
                        df.loc[df["dt"] < ex_dt, "adj_factor"] *= ratio
                        events_applied += 1

        # 2) 股票股利還原（除權：台灣 1 元配股 = 每股配發 0.1 股）
        if "StockExDividendTradingDate" in div.columns:
            stock_rows = div[div["stock_total"] > 0].copy()
            stock_rows["ex_dt"] = pd.to_datetime(stock_rows["StockExDividendTradingDate"], errors="coerce")
            for _, r in stock_rows.dropna(subset=["ex_dt"]).iterrows():
                ex_dt = r["ex_dt"]
                if ex_dt <= min_dt or ex_dt > max_dt:
                    continue
                stock_ratio = float(r["stock_total"]) / 10.0
                if stock_ratio > 0:
                    ratio = 1.0 / (1.0 + stock_ratio)
                    df.loc[df["dt"] < ex_dt, "adj_factor"] *= ratio
                    events_applied += 1

    df["adj_close"] = (df["close"] * df["adj_factor"]).round(4)
    return df, events_applied


def _simulate_single_strategy(df: pd.DataFrame, dip_only: bool = False) -> dict:
    """
    模擬單一 MA20 策略：
    - dip_only=False（MA20 趨勢策略）：收盤 > MA20 且 MA20 > MA60 進場（不限當日漲跌）；收盤 < MA20 出場。
    - dip_only=True （MA20 下跌才買）：收盤 > MA20 且 MA20 > MA60 且「當日收跌（收盤 < 前一日收盤）」才進場，減少追高稀釋；收盤 < MA20 出場。
    """
    in_pos = False
    entry_price = 0.0
    equity = 1.0
    peak_equity = 1.0
    max_dd = 0.0
    wins = 0
    trades = 0
    series = []

    for i in range(len(df)):
        price = float(df["adj_close"].iloc[i])
        prev_price = float(df["adj_close"].iloc[i - 1]) if i > 0 else price
        ma20 = float(df["ma20"].iloc[i])
        ma60 = float(df["ma60"].iloc[i])

        can_enter = (price > ma20 and ma20 > ma60) and (not dip_only or price < prev_price)
        if not in_pos and can_enter:
            in_pos = True
            entry_price = price
        elif in_pos and price < ma20:
            ret = (price - entry_price) / entry_price
            equity *= (1.0 + ret)
            trades += 1
            if ret > 0:
                wins += 1
            in_pos = False
            entry_price = 0.0

        cur_equity = equity * (price / entry_price) if in_pos and entry_price > 0 else equity
        if cur_equity > peak_equity:
            peak_equity = cur_equity
        dd = (cur_equity - peak_equity) / peak_equity
        if dd < max_dd:
            max_dd = dd

        series.append(round((cur_equity - 1.0) * 100.0, 1))

    last_p = float(df["adj_close"].iloc[-1])
    final_equity = equity * (last_p / entry_price) if in_pos and entry_price > 0 else equity
    if in_pos and entry_price > 0:
        trades += 1
        if last_p > entry_price:
            wins += 1

    return {
        "return_pct": round((final_equity - 1.0) * 100.0, 1),
        "win_rate_pct": round((wins / trades) * 100.0, 1) if trades > 0 else 0.0,
        "trade_count": int(trades),
        "max_drawdown_pct": round(max_dd * 100.0, 1),
        "series": series,
    }


def run_ma_backtest(df_price: pd.DataFrame, df_div: pd.DataFrame = None, lookback_days: int = 480) -> dict:
    """
    2 年雙策略歷史回測（還原權息版，含現金股息與股票股利）：
    1. MA20 趨勢策略：還原股價站上 MA20 且 MA20 > MA60 全倉進場，跌破 MA20 全倉出場
    2. MA20 下跌才買：還原股價站上 MA20 且 MA20 > MA60，但僅在當日收跌才進場以減少追高稀釋，跌破 MA20 出場
    3. 對照基準：同期還原權息「買進持有（Buy & Hold）」
    """
    df, div_events = build_adjusted_price_series(df_price, df_div)

    df["ma20"] = df["adj_close"].rolling(20).mean()
    df["ma60"] = df["adj_close"].rolling(60).mean()
    df = df.dropna(subset=["ma20", "ma60"]).tail(lookback_days).reset_index(drop=True)

    if len(df) < 30:
        return {
            "period_label": "資料不足",
            "dividend_adjusted": True,
            "ex_div_events_count": int(div_events),
            "strategy_return_pct": 0.0,
            "dip_strategy_return_pct": 0.0,
            "buy_hold_return_pct": 0.0,
            "win_rate_pct": 0.0,
            "trade_count": 0,
            "max_drawdown_pct": 0.0,
            "dip_win_rate_pct": 0.0,
            "dip_trade_count": 0,
            "dip_max_drawdown_pct": 0.0,
            "curve_dates": [],
            "strategy_curve": [],
            "dip_strategy_curve": [],
            "buy_hold_curve": [],
        }

    trend_res = _simulate_single_strategy(df, dip_only=False)
    dip_res = _simulate_single_strategy(df, dip_only=True)

    base_price = float(df["adj_close"].iloc[0])
    bh_series = [round(((float(p) / base_price) - 1.0) * 100.0, 1) for p in df["adj_close"].tolist()]
    dates_series = [d.strftime("%y/%m/%d") for d in df["dt"].tolist()]

    step = max(1, len(dates_series) // 45)
    idxs = list(range(0, len(dates_series), step))
    if idxs[-1] != len(dates_series) - 1:
        idxs.append(len(dates_series) - 1)

    return {
        "period_label": f"{dates_series[0]} ～ {dates_series[-1]}",
        "dividend_adjusted": True,
        "ex_div_events_count": int(div_events),
        "strategy_return_pct": trend_res["return_pct"],
        "dip_strategy_return_pct": dip_res["return_pct"],
        "buy_hold_return_pct": round(((float(df["adj_close"].iloc[-1]) / base_price) - 1.0) * 100.0, 1),
        "win_rate_pct": trend_res["win_rate_pct"],
        "trade_count": trend_res["trade_count"],
        "max_drawdown_pct": trend_res["max_drawdown_pct"],
        "dip_win_rate_pct": dip_res["win_rate_pct"],
        "dip_trade_count": dip_res["trade_count"],
        "dip_max_drawdown_pct": dip_res["max_drawdown_pct"],
        "curve_dates": [dates_series[i] for i in idxs],
        "strategy_curve": [trend_res["series"][i] for i in idxs],
        "dip_strategy_curve": [dip_res["series"][i] for i in idxs],
        "buy_hold_curve": [bh_series[i] for i in idxs],
    }


def compute_gross_margin_metrics(df_fin: pd.DataFrame) -> dict:
    """從綜合損益表萃取最新單季毛利率與較去年同季變化。"""
    if df_fin.empty or "type" not in df_fin.columns:
        return {"gross_margin": None, "gm_yoy_diff": None}
    rev = df_fin[df_fin["type"] == "Revenue"][["date", "value"]].copy()
    gp = df_fin[df_fin["type"] == "GrossProfit"][["date", "value"]].copy()
    if rev.empty or gp.empty:
        return {"gross_margin": None, "gm_yoy_diff": None}
    rev["rev"] = pd.to_numeric(rev["value"], errors="coerce")
    gp["gp"] = pd.to_numeric(gp["value"], errors="coerce")
    merged = pd.merge(rev[["date", "rev"]], gp[["date", "gp"]], on="date").dropna()
    merged = merged[merged["rev"] > 0].sort_values("date").reset_index(drop=True)
    if merged.empty:
        return {"gross_margin": None, "gm_yoy_diff": None}
    merged["gm"] = (merged["gp"] / merged["rev"]) * 100.0
    latest_gm = round(float(merged["gm"].iloc[-1]), 1)
    gm_yoy_diff = round(latest_gm - float(merged["gm"].iloc[-5]), 1) if len(merged) >= 5 else None
    return {"gross_margin": latest_gm, "gm_yoy_diff": gm_yoy_diff}


def compute_monthly_rev_yoy(df_mrev: pd.DataFrame) -> dict:
    """從月營收表計算最新單月營收年增率（YoY %）。"""
    if df_mrev.empty:
        return {"rev_yoy": None, "rev_month_label": None}
    df = df_mrev.copy()
    df["revenue"] = pd.to_numeric(df.get("revenue", 0), errors="coerce")
    df["revenue_year"] = pd.to_numeric(df.get("revenue_year", 0), errors="coerce")
    df["revenue_month"] = pd.to_numeric(df.get("revenue_month", 0), errors="coerce")
    df = df.dropna(subset=["revenue", "revenue_year", "revenue_month"]).sort_values(["revenue_year", "revenue_month"]).reset_index(drop=True)
    if df.empty:
        return {"rev_yoy": None, "rev_month_label": None}
    latest = df.iloc[-1]
    ly, lm = int(latest["revenue_year"]), int(latest["revenue_month"])
    prev_rows = df[(df["revenue_year"] == ly - 1) & (df["revenue_month"] == lm)]
    if prev_rows.empty or float(prev_rows.iloc[-1]["revenue"]) <= 0:
        return {"rev_yoy": None, "rev_month_label": f"{ly}-{lm:02d}"}
    prev_rev = float(prev_rows.iloc[-1]["revenue"])
    yoy = round(((float(latest["revenue"]) - prev_rev) / prev_rev) * 100.0, 1)
    return {"rev_yoy": yoy, "rev_month_label": f"{ly}-{lm:02d}"}


def compute_industry_benchmark(stocks: list) -> dict:
    """計算前十大半導體同業橫向本益比區間（25% / 50% / 75%）。"""
    valid_pes = [
        float(s["price"]) / float(s["eps_ttm"])
        for s in stocks
        if float(s.get("eps_ttm", 0)) > 0 and float(s.get("price", 0)) > 0
        and 0 < (float(s["price"]) / float(s["eps_ttm"])) < 150
    ]
    pe_series = pd.Series(valid_pes, dtype=float)
    if len(pe_series) >= 3:
        pe_low = round(float(pe_series.quantile(0.25)), 1)
        pe_median = round(float(pe_series.quantile(0.50)), 1)
        pe_high = round(float(pe_series.quantile(0.75)), 1)
    else:
        pe_low, pe_median, pe_high = 18.0, 24.0, 32.0
    return {
        "name": "台股前十大半導體同業基準",
        "sample_count": int(len(pe_series)),
        "pe_low": pe_low,
        "pe_median": pe_median,
        "pe_high": pe_high,
    }


def analyze_stock(stock_info: dict, start_date: str) -> dict:
    """抓取並整合單檔半導體股的基本面、MA 均線、籌碼面與 2 年雙策略回測。"""
    sid = stock_info["id"]
    print(f"正在分析 {sid} {stock_info['name']} ...")

    df_price = fetch_finmind("TaiwanStockPrice", sid, start_date)
    if df_price.empty:
        raise ValueError(f"{sid} 無法取得股價資料")
    df_price_valid = df_price[pd.to_numeric(df_price["close"], errors="coerce") > 0].sort_values("date")
    latest_price = float(df_price_valid.iloc[-1]["close"])
    prev_close = float(df_price_valid.iloc[-2]["close"]) if len(df_price_valid) >= 2 else latest_price
    price_change = round(latest_price - prev_close, 2)
    price_change_pct = round((price_change / prev_close) * 100.0, 2) if prev_close > 0 else 0.0

    ma_data = compute_ma_timeframes(df_price_valid)
    df_div = fetch_finmind("TaiwanStockDividend", sid, start_date)
    backtest_data = run_ma_backtest(df_price_valid, df_div=df_div, lookback_days=480)

    chip_start = (datetime.date.today() - datetime.timedelta(days=75)).isoformat()
    df_inst = fetch_finmind("TaiwanStockInstitutionalInvestorsBuySell", sid, chip_start)
    chips_data = compute_institutional_chips(df_inst, tail_days=20)

    df_per = fetch_finmind("TaiwanStockPER", sid, start_date)
    pe_series = pd.to_numeric(df_per.get("PER", pd.Series(dtype=float)), errors="coerce")
    pe_series = pe_series[(pe_series > 0) & (pe_series < 150)].dropna()
    if len(pe_series) >= 10:
        pe_low = round(float(pe_series.quantile(0.25)), 1)
        pe_median = round(float(pe_series.quantile(0.50)), 1)
        pe_high = round(float(pe_series.quantile(0.75)), 1)
    else:
        pe_low, pe_median, pe_high = 15.0, 22.0, 30.0

    df_fin = fetch_finmind("TaiwanStockFinancialStatements", sid, start_date)
    df_eps = df_fin[df_fin["type"] == "EPS"].copy()
    df_eps["value"] = pd.to_numeric(df_eps["value"], errors="coerce")
    df_eps = df_eps.dropna(subset=["value"]).sort_values("date")
    df_eps["year"] = df_eps["date"].str.slice(0, 4)
    eps_ttm = round(float(df_eps.tail(4)["value"].sum()), 2)
    annual_eps = df_eps.groupby("year")["value"].sum().to_dict()
    gm_data = compute_gross_margin_metrics(df_fin)

    mrev_start = f"{datetime.date.today().year - 2}-01-01"
    df_mrev = fetch_finmind("TaiwanStockMonthRevenue", sid, mrev_start)
    rev_data = compute_monthly_rev_yoy(df_mrev)

    annual_div = {}
    if not df_div.empty and "CashEarningsDistribution" in df_div.columns:
        df_div["cash_div"] = pd.to_numeric(df_div["CashEarningsDistribution"], errors="coerce").fillna(0)
        if "CashStatutorySurplus" in df_div.columns:
            df_div["cash_div"] += pd.to_numeric(df_div["CashStatutorySurplus"], errors="coerce").fillna(0)
        df_div["year"] = df_div["date"].str.slice(0, 4)
        annual_div = df_div.groupby("year")["cash_div"].sum().to_dict()

    current_year = datetime.date.today().year
    years = [str(y) for y in range(current_year - 5, current_year)]
    history_years = years + [f"TTM/{str(current_year)[2:]}"]
    history_eps = [round(float(annual_eps.get(y, 0.0)), 2) for y in years] + [eps_ttm]
    latest_div = round(float(annual_div.get(str(current_year), annual_div.get(str(current_year - 1), 0.0))), 2)
    history_dividends = [round(float(annual_div.get(y, 0.0)), 2) for y in years] + [latest_div]

    out = {
        "id": sid,
        "name": stock_info["name"],
        "industry": stock_info["industry"],
        "price": round(latest_price, 2),
        "prev_close": round(prev_close, 2),
        "price_change": price_change,
        "price_change_pct": price_change_pct,
        "eps_ttm": eps_ttm,
        "pe_low": pe_low,
        "pe_median": pe_median,
        "pe_high": pe_high,
        "latest_dividend": latest_div,
        "history_years": history_years,
        "history_eps": history_eps,
        "history_dividends": history_dividends,
        **gm_data,
        **rev_data,
        **ma_data,
        "chips": chips_data,
        "backtest": backtest_data,
    }
    if "market_cap_b" in stock_info:
        out["market_cap_b"] = stock_info["market_cap_b"]
    return out


def main():
    today = datetime.date.today()
    current_month = today.strftime("%Y-%m")
    force_rebalance = "--force-rebalance" in sys.argv

    prev_data = load_previous_data("data.json")
    prev_month = prev_data.get("constituents_updated_month", "")
    prev_constituents = prev_data.get("constituents", [])

    if force_rebalance or prev_month != current_month or len(prev_constituents) < 10:
        active_stocks, updated_month, rebalance_source = rebalance_top10_semiconductors(today, prev_constituents)
    else:
        print(f"本月 ({current_month}) 已完成市值檢核，沿用本月前十大成分股名單。")
        active_stocks = prev_constituents
        updated_month = prev_month
        rebalance_source = prev_data.get("constituents_source", "TWSE OpenAPI + FinMind 每月自動檢核")

    start_date = f"{today.year - 5}-01-01"
    results = []

    for stock in active_stocks:
        try:
            results.append(analyze_stock(stock, start_date))
        except Exception as exc:
            print(f"略過 {stock['id']}：{exc}")

    industry_benchmark = compute_industry_benchmark(results)
    output = {
        "updated_at": today.isoformat(),
        "source": "Be Smart｜FinMind 半導體基本面 × MA 均線 × 籌碼 × 雙策略回測",
        "constituents_updated_month": updated_month,
        "constituents_source": rebalance_source,
        "constituents": active_stocks,
        "industry_benchmark": industry_benchmark,
        "stocks": results,
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    export_csv(output, "data.csv")
    print(f"完成！已輸出 {len(results)} 檔半導體股完整分析資料至 data.json 與 data.csv（市值檢核月份：{updated_month}）")


def export_csv(output, csv_path="data.csv"):
    """同步輸出 Excel 可直接開啟不亂碼的 UTF-8 BOM CSV 資料表。"""
    bm = output.get("industry_benchmark", {})
    pe_low = float(bm.get("pe_low", 15.0) or 15.0)
    pe_med = float(bm.get("pe_median", 25.0) or 25.0)
    pe_high = float(bm.get("pe_high", 35.0) or 35.0)
    updated_at = output.get("updated_at", "")

    headers = [
        "股票代號", "股票名稱", "細分產業", "市值(億)", "最新股價", "昨收價", "漲跌幅(%)",
        "近四季EPS", "目前本益比", "同業中位本益比", "便宜價", "合理價", "昂貴價",
        "最新月營收YoY(%)", "毛利率(%)", "最新現金股利", "現金殖利率(%)",
        "MA5", "MA20", "MA60", "均線訊號",
        "外資近5日買賣超(張)", "投信近5日買賣超(張)", "三大法人近5日合計(張)", "法人籌碼訊號",
        "MA20趨勢2年報酬(%)", "MA20下跌才買2年報酬(%)", "買進持有2年報酬(%)", "趨勢勝率(%)", "資料日期"
    ]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for s in output.get("stocks", []):
            price = float(s.get("price") or 0)
            prev = float(s.get("prev_close") or 0)
            chg_pct = round((price - prev) / prev * 100, 2) if prev > 0 else ""
            eps = float(s.get("eps_ttm") or 0)
            pe = round(price / eps, 2) if eps > 0 else ""
            cheap = round(eps * pe_low, 1) if eps > 0 else ""
            fair = round(eps * pe_med, 1) if eps > 0 else ""
            exp = round(eps * pe_high, 1) if eps > 0 else ""
            div = float(s.get("latest_dividend") or 0)
            dy = round(div / price * 100, 2) if price > 0 else ""
            tf = (s.get("timeframes") or {}).get("daily") or {}
            ch = s.get("chips") or {}
            bt = s.get("backtest") or {}
            writer.writerow([
                s.get("id", ""),
                s.get("name", ""),
                s.get("industry", ""),
                s.get("market_cap_b", ""),
                price if price else "",
                prev if prev else "",
                chg_pct,
                eps if eps else "",
                pe,
                round(pe_med, 2),
                cheap,
                fair,
                exp,
                s.get("rev_yoy", ""),
                s.get("gross_margin", ""),
                div if div else "",
                dy,
                tf.get("latest_ma5", ""),
                tf.get("latest_ma20", ""),
                tf.get("latest_ma60", ""),
                tf.get("ma_signal", s.get("ma_signal", "")),
                ch.get("foreign_5d", ""),
                ch.get("trust_5d", ""),
                ch.get("total_5d", ""),
                ch.get("chip_signal", ""),
                bt.get("strategy_return_pct", ""),
                bt.get("dip_strategy_return_pct", ""),
                bt.get("buy_hold_return_pct", ""),
                bt.get("win_rate_pct", ""),
                updated_at,
            ])


if __name__ == "__main__":
    main()