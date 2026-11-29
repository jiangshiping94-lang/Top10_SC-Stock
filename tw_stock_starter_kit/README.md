# 台股基本面估價靜態網站（路線 A 範例專案）

這是一份專為程式設計課設計的台股基本面估價專案，採用 **「Python 抓資料並產出 JSON ＋ 純靜態 HTML 網頁呈現」** 的架構，免架設伺服器就能免費部署到 GitHub Pages。

## 專案檔案說明
- `fetch_and_calc.py`：呼叫 [FinMind API](https://finmind.github.io/) 抓取歷年 EPS、股利、收盤價與本益比，計算估價區間後輸出 `data.json`。
- `data.json`：整理好的個股估價資料（已內建 2026/11 真實財報資料，執行 Python 腳本後會覆寫更新）。
- `index.html`：純靜態互動網頁，會自動讀取同資料夾的 `data.json`，也支援手動上傳 JSON 檔與即時試算未來目標價。

## 快速上手（3 步驟）

### 步驟 1：在自己電腦跑 Python 更新資料
打開終端機（Terminal / 命令提示字元），安裝兩個常用套件並執行腳本：
```bash
pip install requests pandas
python fetch_and_calc.py
```
執行成功後，同資料夾內會更新一份最新的 `data.json`。你也可以打開 `fetch_and_calc.py` 修改最上方的 `STOCKS` 清單，換成你想分析的台股代號。

### 步驟 2：在瀏覽器預覽網站
直接用瀏覽器點開 `index.html` 就能看到畫面（點擊右上角「載入 data.json」可測試剛剛跑出來的新資料）。

### 步驟 3：免費上傳到 GitHub Pages 取得公開網址
1. 註冊並登入 [GitHub](https://github.com/)，點右上角 **+** → **New repository**，輸入專案名稱（例如 `tw-stock-valuation`），勾選 **Public** 後建立。
2. 進入專案後點 **uploading an existing file**，把 `index.html`、`data.json` 與 `fetch_and_calc.py` 拖拉進去並按 **Commit changes**。
3. 點上方 **Settings** → 左側 **Pages** → 在 **Branch** 選擇 `main` 與 `/ (root)` → 按 **Save**。
4. 等待 1～2 分鐘重新整理，畫面上方就會出現你的公開網站網址（`https://你的帳號.github.io/tw-stock-valuation/`）。
