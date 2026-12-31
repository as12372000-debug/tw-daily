# 台股日報（全程用手機設定）

每天收盤後自動跑，手機看網頁、Telegram 收摘要。免費，不用電腦。

**台股日報**（每天 17:00）：加權指數、三大法人買賣金額、自選股（含外資/投信張數）、
類股漲跌、爆量長紅、創 20 日新高、外資連買、投信連買。

**美股晨報**（台灣週二到週六 06:30）：S&P 500、那斯達克、道瓊、費城半導體、VIX、
台積電 ADR 換算台幣與溢價、美元／台幣、美股自選。開盤前看完就知道今天台股的風向。

**消息面燈號**（自選股每一支）：把四種公開資料整理成燈號，紅＝偏多、綠＝偏空、灰＝中性。
- 趨勢：收盤價在 20 日均線之上或之下
- 籌碼：外資＋投信近 3 日合計買超或賣超
- 營收：最新月營收的年增率（公開資訊觀測站）
- 消息：當天重大訊息＋近兩天新聞標題，用關鍵字粗分正負面
三個以上偏多、沒有偏空 → 「偏多」；兩個以上偏空 → 「偏空」；其他是「中性」。
另外會列出「全市場警示重訊」（停工、訴訟、虧損、處分等字眼）。

燈號只是把資料整理在一起，**不是買賣訊號**。關鍵字判斷很粗，標題一定要點開自己看。

**模擬交易**（衛星部位的規則，用假錢跑）：
- 0050 站上 20 日均線才開新倉
- 進場：站上 20 日均線、外資＋投信 3 日買超、營收年增為正、沒有負面重訊、成交額 ≥ 1 億，
  符合的股票依「法人買超 ÷ 20 日均量」排序，挑最強的補滿空位
- 每檔風險 2%、停損 -8%（每檔約投入資產的 25%），最多 4 檔
- 收盤跌破 -8% → 隔天開盤停損；跌破 20 日均線 → 全賣；漲 20% → 先賣一半
- 連虧 3 筆暫停 20 個交易日
- 收盤後產生訊號，隔天用開盤價成交，扣手續費 0.1425%（最低 20 元）和證交稅 0.3%
- 報告會顯示總資產、報酬率和同期 0050 對照、持股、明天要做的動作、已平倉紀錄
- 數字都在 `config.json` 的 `paper` 裡；`start_cash` 是模擬本金

跑滿 3 個月再看：報酬有沒有贏 0050？贏了才考慮用真錢照做。

兩份報告在同一個網站，頁面右上角可以互相切換。

**台股 Shorts 短影片**（跟著台股日報一起跑）：每個交易日收盤後自動做一支約 30 秒的直式影片
（1080×1920，大盤、三大法人、權值股、類股），連同標題、口播腳本、說明欄放在網站的
`/shorts/` 頁面（例如 https://as12372000-debug.github.io/tw-daily/shorts/ ），保留最近 10 天。
手機打開就能下載影片、按按鈕複製標題和說明欄，再自己上傳 YouTube（程式不會上傳到任何地方）。
想重做當天的影片：Actions → 台股每日報告 → Run workflow → 選「只重做 Shorts」。

## 一、建立 GitHub 專案（Safari 開 github.com）
1. 右上角「+」→ New repository，名稱例如 `tw-daily`，選 **Public**（免費 Pages 需要）→ Create
2. 點「uploading an existing file」，把壓縮檔解開後的**所有檔案**上傳
   - `.github/workflows/` 是隱藏資料夾，iPhone 上傳可能漏掉裡面的 `daily.yml` 和 `us.yml`。漏掉的話：
     Add file → Create new file，檔名輸入 `.github/workflows/daily.yml`，把內容貼上；`us.yml` 同樣做一次
3. Commit changes

## 二、開權限
- Settings → Actions → General → 最下面 Workflow permissions 選 **Read and write** → Save

## 三、開網頁
- Settings → Pages → Source 選 Deploy from a branch → Branch 選 `main`、資料夾 `/docs` → Save
- 網址會是 `https://你的帳號.github.io/tw-daily/`，Safari 打開後「分享 → 加入主畫面」

## 四、Telegram（可選）
1. Telegram 找 @BotFather → `/newbot` → 拿到 token
2. 傳一句話給你的 bot，Safari 打開 `https://api.telegram.org/bot<token>/getUpdates`，找 `"chat":{"id":` 後面的數字
3. Settings → Secrets and variables → Actions → New repository secret，新增 `TG_TOKEN` 和 `TG_CHAT`

## 五、改設定（config.json，點檔案 → 鉛筆圖示編輯）
- `watchlist`：自選股代號
- `page_url`：填你的網頁網址，Telegram 摘要就會附連結
- `us.watchlist`：美股自選代號（例如 NVDA、AAPL）
- `us.indices`：要看的美股指數
- `screens`：篩選條件，例如 `vol_mult` 爆量倍數、`min_up_pct` 漲幅、`min_streak_lots` 連買張數

## 六、第一次執行
Actions → 台股每日報告 → Run workflow；再到 美股晨報 → Run workflow。
建議先跑台股，美股頁的 ADR 溢價需要台積電的台股收盤價。綠勾 = 成功；紅叉點進去看錯誤，截圖給 Claude。

## 須知
- 每週一到五 17:00 執行，22:00 補跑一次；休市日自動跳過
- 爆量和新高需要累積 20 個交易日，前四週會顯示「累積中」；法人連買第一天就能用
- 美股資料來自 Yahoo Finance 的非官方介面，偶爾會擋 GitHub 的伺服器；失敗時隔天通常就恢復
- 台積電 ADR 溢價 = ADR 價格 × 匯率 ÷ 5 ÷ 2330 收盤，平常就有正溢價，要看的是變化
- 新聞標題來自 Google 新聞 RSS，只放標題和連結
- 只含上市股票，上櫃（櫃買）目前沒有
- 漲是紅色、跌是綠色（台股慣例）
- GitHub 的排程偶爾會延遲 10–30 分鐘
- 篩選結果只是條件比對，不是買賣建議

## 台股選股網頁（stock_ai.py，只分析不下單，不用任何 AI，小白版）

每個交易日台北 07:30（美股收盤後）自動跑，07:55 補跑一次；網址 `https://你的帳號.github.io/tw-daily/stock-ai/`。
- 掃描上市＋上櫃、5–20 元、日均量 ≥ 1,000 張的個股和 ETF，挑 3–5 檔（爆量、跳空、急漲、RSI＋MACD 同向，只看偏多）
- 每檔算支撐壓力、進場區（回到 5 日線附近）、停損、目標、報酬風險比；不到 1:3 標成「不符規則」，但照樣列出來，決定權在你
- 新聞：台灣＋美國的公開 RSS 標題和公開資訊觀測站重大訊息，關鍵字粗分正負面；熱度＝兩天新聞數
- 風控：本金預設 1 萬元，夠一張就買整張、不夠才買零股；每筆停損最多虧 3%（300 元，含手續費最低 20 元和稅）、單筆最多 100%、一天虧 3% 停手、同時最多 2 檔，都是 config.json 的預設值，可以改
- 最上面先列今天的股（代號、名稱、進場、停損、目標、理由），下面才是各角色
- 虛擬交易：每天推薦的股票用假錢 1 萬元照做（隔天開盤價買；收盤跌破停損、到目標或持有滿 10 天，隔天開盤價賣；含手續費和稅），買多少、理由、預估、何時為何賣、損益都記在 `data/stock_ai/paper.json`，網頁顯示勝率和總報酬
- 每檔有紅黃綠燈、技術分（均線、布林、KD、MACD 各 25 分）、公司在做什麼、外資投信和融資、台指期夜盤順風逆風，網頁最下面有名詞小辭典
- 參考：[stock-strategies-only](https://github.com/kevin801221/stock-strategies-only)（MIT，技術分數和夜盤做法）、[FinMind](https://github.com/FinMind/FinMind) 公開 API（法人、融資、夜盤，不用帳號；想提高次數可設 Secret `FINMIND_TOKEN`）、[twstock](https://github.com/mlouielu/twstock)（同樣是證交所資料來源）。程式是自己寫的，沒有複製它們的程式碼。
- 同時產生 `today.txt`、`today.json`，給股市交易員頻道的 Claude 讀，寫最後判斷
- 數字都在 `config.json` 的 `stock_ai`

推播：ntfy App 訂閱 `config.json` 裡 `stock_ai.ntfy_topic` 的主題名就會收到（內容和公開網頁一樣）。想換成不公開的主題，設 Secret `NTFY_TOPIC_STOCK`，會優先使用。

選填的 Secrets（Settings → Secrets and variables → Actions → New repository secret）：
- `STOCK_ACCOUNT`（選填）：本金台幣金額，不想把本金寫在公開的 config.json 就設這個，會優先使用

第一次：Actions → 台股選股網頁 → Run workflow 選 backfill 補歷史（只要一次），再選 run。離線測試：`python test_stock_ai.py`
