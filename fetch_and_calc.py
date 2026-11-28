"""
台股前十大半導體同業相對估價 + 成交量與 KD 指標腳本（路線 A）
資料來源：FinMind API (https://finmind.github.io/)

策略說明：
1. 鎖定台股上市市值前十大半導體企業，確保產業屬性與本益比結構相近。
2. 同時計算：
   - 【半導體前十大同業基準本益比】：彙整前十大中獲利企業的目前本益比，取 25%（便宜）/ 50%（合理）/ 75%（昂貴）。
   - 【個股自身五年歷史本益比】：保留每檔個股過去 5 年的本益比四分位數，供網頁一鍵切換對照。
3. 共用日股價資料計算成交量（張數）與標準 KD(9, 3, 3)，不增加額外 API 次數。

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


def compute_kd_and_volume(df_price: pd.DataFrame, period: int = 9, tail_days: int = 20) -> dict:
    """由日成交資料計算成交量（張數）與標準台股 KD(9, 3, 3) 指標。"""
    df = df_price.copy()
    for col in ("close", "max", "min", "Trading_Volume"):
        df[col] = pd.to_numeric(df.get(col, 0), errors="coerce")
    df = df.dropna(subset=["close", "max", "min"]).sort_values("date")
    df = df[df["close"] > 0].reset_index(drop=True)

    df["volume_lots"] = (df["Trading_Volume"].fillna(0) / 1000.0).round(0)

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

    recent = df.tail(tail_days)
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
    avg_vol_5d = int(round(float(recent["volume_lots"].tail(5).mean())))

    return {
        "latest_volume_lots": latest_vol,
        "avg_volume_5d": avg_vol_5d,
        "latest_k": latest_k,
        "latest_d": latest_d,
        "kd_signal": kd_signal,
        "recent_dates": [str(d)[5:] for d in recent["date"].tolist()],
        "recent_volumes": [int(v) for v in recent["volume_lots"].tolist()],
        "recent_k": recent["k"].tolist(),
        "recent_d": recent["d"].tolist(),
    }


def compute_industry_benchmark(stocks: list) -> dict:
    """彙整同業中獲利且本益比合理的公司，計算半導體產業橫向本益比區間（25% / 50% / 75%）。"""
    valid_pes = []
    for s in stocks:
        eps = float(s.get("eps_ttm", 0))
        price = float(s.get("price", 0))
        if eps > 0 and price > 0:
            pe = price / eps
            # 排除極端異常值（> 150 倍）避免單一公司拉歪產業基準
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
    """抓取單檔個股財報、股價、本益比、股利，並計算成交量與 KD 指標。"""
    sid = stock_info["id"]
    print(f"正在抓取 {sid} {stock_info['name']} ...")

    # 1) 最新收盤價 + 成交量與 KD 指標
    df_price = fetch_finmind("TaiwanStockPrice", sid, start_date)
    if df_price.empty:
        raise ValueError(f"{sid} 無法取得股價資料")
    df_price_valid = df_price[pd.to_numeric(df_price["close"], errors="coerce") > 0].sort_values("date")
    latest_price = float(df_price_valid.iloc[-1]["close"])
    prev_close = float(df_price_valid.iloc[-2]["close"]) if len(df_price_valid) >= 2 else latest_price
    price_change = round(latest_price - prev_close, 2)
    price_change_pct = round((price_change / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
    tech_data = compute_kd_and_volume(df_price_valid, period=9, tail_days=20)

    # 2) 個股自身近五年本益比區間（保留作為對照組）
    df_per = fetch_finmind("TaiwanStockPER", sid, start_date)
    pe_series = pd.to_numeric(df_per.get("PER", pd.Series(dtype=float)), errors="coerce")
    pe_series = pe_series[(pe_series > 0) & (pe_series < 150)].dropna()
    if len(pe_series) >= 10:
        pe_low = round(float(pe_series.quantile(0.25)), 1)
        pe_median = round(float(pe_series.quantile(0.50)), 1)
        pe_high = round(float(pe_series.quantile(0.75)), 1)
    else:
        pe_low, pe_median, pe_high = 15.0, 22.0, 30.0

    # 3) 綜合損益表 -> EPS
    df_fin = fetch_finmind("TaiwanStockFinancialStatements", sid, start_date)
    df_eps = df_fin[df_fin["type"] == "EPS"].copy()
    df_eps["value"] = pd.to_numeric(df_eps["value"], errors="coerce")
    df_eps = df_eps.dropna(subset=["value"]).sort_values("date")
    df_eps["year"] = df_eps["date"].str.slice(0, 4)

    eps_ttm = round(float(df_eps.tail(4)["value"].sum()), 2)
    annual_eps = df_eps.groupby("year")["value"].sum().to_dict()

    # 4) 歷年現金股利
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

    # 計算前十大半導體同業橫向本益比基準
    industry_benchmark = compute_industry_benchmark(results)
    print(
        f"半導體同業本益比基準（有效樣本 {industry_benchmark['sample_count']} 檔）："
        f"便宜 {industry_benchmark['pe_low']}x / 合理 {industry_benchmark['pe_median']}x / 昂貴 {industry_benchmark['pe_high']}x"
    )

    output = {
        "updated_at": today.isoformat(),
        "source": "FinMind API｜前十大半導體同業估價",
        "industry_benchmark": industry_benchmark,
        "stocks": results,
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"完成！已輸出 {len(results)} 檔半導體股估價與技術指標資料至 data.json")


if __name__ == "__main__":
    main()
