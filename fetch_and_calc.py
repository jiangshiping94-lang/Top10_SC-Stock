"""
台股前十大半導體同業相對估價 + 價值陷阱防雷（月營收 YoY、毛利率）+ 成交量與 KD 指標腳本（路線 A）
資料來源：FinMind API (https://finmind.github.io/)

使用方式：
1. 安裝套件：pip install requests pandas
2. 執行腳本：python fetch_and_calc.py（或在 Jupyter Notebook 貼上執行）
3. 產出檔案：同目錄下的 data.json
"""

import json
import datetime
import requests
import pandas as pd

# ---------------------------------------------------------
# 1. 台股上市市值前十大半導體公司（可依需求增減）
# ---------------------------------------------------------
STOCKS = [
    {"id": "2330", "name": "台積電", "industry": "半導體｜晶圓代工"},
    {"id": "2454", "name": "聯發科", "industry": "半導體｜IC設計"},
    {"id": "3711", "name": "日月光投控", "industry": "半導體｜封裝測試"},
    {"id": "2303", "name": "聯電", "industry": "半導體｜晶圓代工"},
    {"id": "2408", "name": "南亞科", "industry": "半導體｜記憶體"},
    {"id": "3443", "name": "創意", "industry": "半導體｜ASIC/IP"},
    {"id": "2344", "name": "華邦電", "industry": "半導體｜記憶體"},
    {"id": "2379", "name": "瑞昱", "industry": "半導體｜IC設計"},
    {"id": "3661", "name": "世芯-KY", "industry": "半導體｜ASIC設計"},
    {"id": "3034", "name": "聯詠", "industry": "半導體｜IC設計"},
]

# 選填：到 https://finmindtrade.com/ 免費註冊可取得 Token（額度 300 -> 600 次/小時）
FINMIND_TOKEN = ""
API_URL = "https://api.finmindtrade.com/api/v4/data"


def fetch_finmind(dataset: str, stock_id: str, start_date: str) -> pd.DataFrame:
    """呼叫 FinMind REST API 並回傳 pandas DataFrame。"""
    params = {
        "dataset": dataset,
        "data_id": stock_id,
        "start_date": start_date,
    }
    if FINMIND_TOKEN:
        params["token"] = FINMIND_TOKEN

    resp = requests.get(API_URL, params=params, timeout=20)
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("status") != 200 or not payload.get("data"):
        return pd.DataFrame()
    return pd.DataFrame(payload["data"])


def _calc_ohlc_kd_series(df_bars: pd.DataFrame, period: int, tail_bars: int, date_fmt: str) -> dict:
    """針對單一週期（日/週/月）的 OHLCV DataFrame 計算 MA5、MA20、成交量與 KD(9,3,3)。"""
    df = df_bars.copy().reset_index(drop=True)
    df["volume_lots"] = (df["Trading_Volume"].fillna(0) / 1000.0).round(0)
    df["ma5"] = df["close"].rolling(window=5, min_periods=1).mean().round(2)
    df["ma20"] = df["close"].rolling(window=20, min_periods=1).mean().round(2)

    low_n = df["min"].rolling(window=period, min_periods=1).min()
    high_n = df["max"].rolling(window=period, min_periods=1).max()
    denom = high_n - low_n
    rsv_series = ((df["close"] - low_n) / denom.replace(0, pd.NA) * 100.0).fillna(50.0)

    k_vals, d_vals = [], []
    k_prev, d_prev = 50.0, 50.0
    for rsv in rsv_series:
        k_curr = (2.0 / 3.0) * k_prev + (1.0 / 3.0) * float(rsv)
        d_curr = (2.0 / 3.0) * d_prev + (1.0 / 3.0) * k_curr
        k_vals.append(round(k_curr, 1))
        d_vals.append(round(d_curr, 1))
        k_prev, d_prev = k_curr, d_curr

    df["k"] = k_vals
    df["d"] = d_vals

    recent = df.tail(tail_bars)
    latest_k = float(recent["k"].iloc[-1])
    latest_d = float(recent["d"].iloc[-1])
    prev_k = float(recent["k"].iloc[-2]) if len(recent) >= 2 else latest_k
    prev_d = float(recent["d"].iloc[-2]) if len(recent) >= 2 else latest_d

    if prev_k <= prev_d and latest_k > latest_d:
        kd_signal = "黃金交叉（偏多）"
    elif prev_k >= prev_d and latest_k < latest_d:
        kd_signal = "死亡交叉（偏空）"
    elif latest_k >= 80:
        kd_signal = "高檔超買（K≥80）"
    elif latest_k <= 20:
        kd_signal = "低檔超賣（K≤20）"
    else:
        kd_signal = "中性整理"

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
        "latest_k": latest_k,
        "latest_d": latest_d,
        "kd_signal": kd_signal,
        "dates": dates,
        "ohlc": ohlc,
        "ma5": recent["ma5"].tolist(),
        "ma20": recent["ma20"].tolist(),
        "volumes": [int(v) for v in recent["volume_lots"].tolist()],
        "k": recent["k"].tolist(),
        "d": recent["d"].tolist(),
    }


def compute_kd_and_volume(df_price: pd.DataFrame, period: int = 9, tail_days: int = 45) -> dict:
    """由日成交資料一次計算「日線、週線、月線」三種週期的 K 線、成交量與 KD(9, 3, 3)。"""
    df = df_price.copy()
    for col in ("open", "close", "max", "min", "Trading_Volume"):
        df[col] = pd.to_numeric(df.get(col, 0), errors="coerce")
    df["dt"] = pd.to_datetime(df["date"], errors="coerce")
    df = df.dropna(subset=["dt", "close", "max", "min"]).sort_values("dt")
    df = df[df["close"] > 0].reset_index(drop=True)
    df["open"] = df["open"].where(df["open"] > 0, df["close"])

    # 1) 日線（近 45 個交易日）
    daily = _calc_ohlc_kd_series(df, period=period, tail_bars=tail_days, date_fmt="%m-%d")

    # 2) 週線（近 52 週，以每週最後交易日為標籤）
    df["week_period"] = df["dt"].dt.to_period("W-FRI")
    df_w = df.groupby("week_period", sort=True).agg(
        dt=("dt", "last"),
        open=("open", "first"),
        max=("max", "max"),
        min=("min", "min"),
        close=("close", "last"),
        Trading_Volume=("Trading_Volume", "sum"),
    ).reset_index(drop=True)
    weekly = _calc_ohlc_kd_series(df_w, period=period, tail_bars=52, date_fmt="%y/%m/%d")

    # 3) 月線（近 48 個月）
    df["month_period"] = df["dt"].dt.to_period("M")
    df_m = df.groupby("month_period", sort=True).agg(
        dt=("dt", "last"),
        open=("open", "first"),
        max=("max", "max"),
        min=("min", "min"),
        close=("close", "last"),
        Trading_Volume=("Trading_Volume", "sum"),
    ).reset_index(drop=True)
    monthly = _calc_ohlc_kd_series(df_m, period=period, tail_bars=48, date_fmt="%Y-%m")

    return {
        "latest_volume_lots": daily["latest_volume_lots"],
        "avg_volume_5d": daily["avg_volume_5d"],
        "latest_k": daily["latest_k"],
        "latest_d": daily["latest_d"],
        "kd_signal": daily["kd_signal"],
        "recent_dates": daily["dates"],
        "recent_ohlc": daily["ohlc"],
        "recent_ma5": daily["ma5"],
        "recent_ma20": daily["ma20"],
        "recent_volumes": daily["volumes"],
        "recent_k": daily["k"],
        "recent_d": daily["d"],
        "timeframes": {
            "daily": daily,
            "weekly": weekly,
            "monthly": monthly,
        },
    }


def compute_gross_margin_metrics(df_fin: pd.DataFrame) -> dict:
    """從已抓好的綜合損益表萃取最新單季毛利率與較去年同期變化（百分點）。"""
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
    # 與去年同季（往前 4 季）比較
    gm_yoy_diff = None
    if len(merged) >= 5:
        prev_year_gm = float(merged["gm"].iloc[-5])
        gm_yoy_diff = round(latest_gm - prev_year_gm, 1)

    return {"gross_margin": latest_gm, "gm_yoy_diff": gm_yoy_diff}


def compute_monthly_rev_yoy(df_mrev: pd.DataFrame) -> dict:
    """從月營收表計算最新單月營收年增率（YoY %）。"""
    if df_mrev.empty:
        return {"rev_yoy": None, "rev_month_label": None}

    df = df_mrev.copy()
    df["revenue"] = pd.to_numeric(df.get("revenue", 0), errors="coerce")
    df["revenue_year"] = pd.to_numeric(df.get("revenue_year", 0), errors="coerce")
    df["revenue_month"] = pd.to_numeric(df.get("revenue_month", 0), errors="coerce")
    df = df.dropna(subset=["revenue", "revenue_year", "revenue_month"])
    df = df.sort_values(["revenue_year", "revenue_month"]).reset_index(drop=True)
    if df.empty:
        return {"rev_yoy": None, "rev_month_label": None}

    latest = df.iloc[-1]
    ly, lm = int(latest["revenue_year"]), int(latest["revenue_month"])
    rev_label = f"{ly}-{lm:02d}"
    prev_rows = df[(df["revenue_year"] == ly - 1) & (df["revenue_month"] == lm)]
    if prev_rows.empty or float(prev_rows.iloc[-1]["revenue"]) <= 0:
        return {"rev_yoy": None, "rev_month_label": rev_label}

    prev_rev = float(prev_rows.iloc[-1]["revenue"])
    yoy = round(((float(latest["revenue"]) - prev_rev) / prev_rev) * 100.0, 1)
    return {"rev_yoy": yoy, "rev_month_label": rev_label}


def compute_industry_benchmark(stocks: list) -> dict:
    """彙整同業中獲利且本益比合理的公司，計算半導體產業橫向本益比區間（25% / 50% / 75%）。"""
    valid_pes = []
    for s in stocks:
        eps = float(s.get("eps_ttm", 0))
        price = float(s.get("price", 0))
        if eps > 0 and price > 0:
            pe = price / eps
            if 0 < pe < 150:
                valid_pes.append(pe)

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
    """抓取單檔個股財報、股價、本益比、股利與月營收，計算估價、防雷體質與 KD 指標。"""
    sid = stock_info["id"]
    print(f"正在抓取 {sid} {stock_info['name']} ...")

    # 1) 最新收盤價、漲跌 + 成交量與 KD 指標
    df_price = fetch_finmind("TaiwanStockPrice", sid, start_date)
    if df_price.empty:
        raise ValueError(f"{sid} 無法取得股價資料")
    df_price_valid = df_price[pd.to_numeric(df_price["close"], errors="coerce") > 0].sort_values("date")
    latest_price = float(df_price_valid.iloc[-1]["close"])
    prev_close = float(df_price_valid.iloc[-2]["close"]) if len(df_price_valid) >= 2 else latest_price
    price_change = round(latest_price - prev_close, 2)
    price_change_pct = round((price_change / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
    tech_data = compute_kd_and_volume(df_price_valid, period=9, tail_days=45)

    # 2) 個股自身近五年本益比區間
    df_per = fetch_finmind("TaiwanStockPER", sid, start_date)
    pe_series = pd.to_numeric(df_per.get("PER", pd.Series(dtype=float)), errors="coerce")
    pe_series = pe_series[(pe_series > 0) & (pe_series < 150)].dropna()
    if len(pe_series) >= 10:
        pe_low = round(float(pe_series.quantile(0.25)), 1)
        pe_median = round(float(pe_series.quantile(0.50)), 1)
        pe_high = round(float(pe_series.quantile(0.75)), 1)
    else:
        pe_low, pe_median, pe_high = 15.0, 22.0, 30.0

    # 3) 綜合損益表 -> EPS + 毛利率防雷指標
    df_fin = fetch_finmind("TaiwanStockFinancialStatements", sid, start_date)
    df_eps = df_fin[df_fin["type"] == "EPS"].copy()
    df_eps["value"] = pd.to_numeric(df_eps["value"], errors="coerce")
    df_eps = df_eps.dropna(subset=["value"]).sort_values("date")
    df_eps["year"] = df_eps["date"].str.slice(0, 4)

    eps_ttm = round(float(df_eps.tail(4)["value"].sum()), 2)
    annual_eps = df_eps.groupby("year")["value"].sum().to_dict()
    gm_data = compute_gross_margin_metrics(df_fin)

    # 4) 月營收 -> 最新單月營收年增率（YoY）防雷指標
    mrev_start = f"{datetime.date.today().year - 2}-01-01"
    df_mrev = fetch_finmind("TaiwanStockMonthRevenue", sid, mrev_start)
    rev_data = compute_monthly_rev_yoy(df_mrev)

    # 5) 歷年現金股利
    df_div = fetch_finmind("TaiwanStockDividend", sid, start_date)
    annual_div = {}
    if not df_div.empty:
        div_col = "CashEarningsDistribution"
        if div_col in df_div.columns:
            df_div["cash_div"] = pd.to_numeric(df_div[div_col], errors="coerce").fillna(0)
            if "CashStatutorySurplus" in df_div.columns:
                df_div["cash_div"] += pd.to_numeric(df_div["CashStatutorySurplus"], errors="coerce").fillna(0)
            df_div["year"] = df_div["date"].str.slice(0, 4)
            annual_div = df_div.groupby("year")["cash_div"].sum().to_dict()

    current_year = datetime.date.today().year
    years = [str(y) for y in range(current_year - 5, current_year)]
    history_years = years + [f"TTM/{str(current_year)[2:]}"]
    history_eps = [round(float(annual_eps.get(y, 0.0)), 2) for y in years] + [eps_ttm]
    latest_div = round(
        float(annual_div.get(str(current_year), annual_div.get(str(current_year - 1), 0.0))),
        2,
    )
    history_dividends = [round(float(annual_div.get(y, 0.0)), 2) for y in years] + [latest_div]

    return {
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
        **tech_data,
    }


def main():
    today = datetime.date.today()
    start_date = f"{today.year - 5}-01-01"
    results = []

    for stock in STOCKS:
        try:
            results.append(analyze_stock(stock, start_date))
        except Exception as exc:
            print(f"略過 {stock['id']}：{exc}")

    industry_benchmark = compute_industry_benchmark(results)
    print(
        f"半導體同業本益比基準（有效樣本 {industry_benchmark['sample_count']} 檔）："
        f"便宜 {industry_benchmark['pe_low']}x / 合理 {industry_benchmark['pe_median']}x / 昂貴 {industry_benchmark['pe_high']}x"
    )

    output = {
        "updated_at": today.isoformat(),
        "source": "FinMind API｜前十大半導體同業估價＋體質防雷",
        "industry_benchmark": industry_benchmark,
        "stocks": results,
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"完成！已輸出 {len(results)} 檔半導體股完整估價與防雷指標至 data.json")


if __name__ == "__main__":
    main()
