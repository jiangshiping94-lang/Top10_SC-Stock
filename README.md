# Be Smart｜台股半導體前十大分析工具

## 核心功能
- **每月市值自動換檔**：`fetch_and_calc.py` 每月自動檢查一次台股上市半導體族群最新市值（TWSE OpenAPI + FinMind），自動更新前十大成分股名單（也可加 `--force-rebalance` 立即重檢）。
- **2 年還原權息雙策略歷史回測（含現金股息與股票股利）**：同時計算並繪製三條曲線：
  1. **MA20 趨勢策略**（站上 MA20 且 MA20 > MA60 進場，跌破 MA20 出場）
  2. **MA20 下跌才買**（站上 MA20 且 MA20 > MA60 且當日收跌才進場，減少追高稀釋）
  3. **買進持有（Buy & Hold）**
- **同業本益比估值 × MA5/20/60 日週月 K 線 × 三大法人籌碼**
- **消息面頁籤**：集中連結 Economic Calendar（CPI／非農／失業率）、Polymarket、公開資訊觀測站（MOPS）與台股法說會／重大訊息。
- **時間差說明**：台股 13:30 收盤，最新盤後與籌碼資料最快於 15:30 後導入網站。

## 部署到 GitHub Pages
1. 將本壓縮檔內的 `index.html`、`fetch_and_calc.py` 上傳覆蓋至你的 GitHub Repository。
2. GitHub Actions 每日盤後執行 `python fetch_and_calc.py` 產生最新 `data.json` 並自動發佈。
