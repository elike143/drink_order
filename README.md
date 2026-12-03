# 訂飲料系統 drink_order

揪團訂飲料用的小網站：開一張單、把連結丟進群組，大家各自點，最後一鍵結單。價格由後端照菜單和加料規則算，不靠前端。

這是我轉職後端工程師培訓的結訓專題，主要練 API 設計和資料庫設計。

<img width="1820" height="827" alt="點餐畫面" src="<img width="1008" height="513" alt="image" src="https://github.com/user-attachments/assets/ed875c20-e07d-402e-aa52-ff76512aeb65" />
" />

線上版：https://drink-order-8h9v.onrender.com/
（Render 免費方案，閒置 15 分鐘會休眠，第一次打開要等大約 1 分鐘）

## 做了什麼

- Google 登入：登入後才能看訂單、開單、點飲料；點單名字預設填 Google 帳號名字，可以改
- 開單：目前支援五十嵐和得正
- 點飲料：選尺寸、甜度、冰塊、加料，換選項時價格會即時向後端試算
- 明細：依點單的人分組，算出每人小計和總金額
- 結單、刪除：只有開單或點單的本人，或管理者才能做
- 操作紀錄：開單、點杯、結單、刪單、刪杯都會記下是哪個帳號、什麼時候做的

技術：FastAPI、PostgreSQL、SQLAlchemy、Pydantic、Docker Compose、Google 登入（Google Identity Services）、JWT。前端是單一個 HTML 檔，部署在 Render，資料庫放在 Neon。

## 為什麼這樣設計

**價格只在後端算。**
前端畫面上會顯示試算價格，但點單送出時，後端不收前端傳來的價格，一律用 `cup_price()` 重新算一次。如果後端直接相信前端，有人打開開發者工具把 `price` 改成 1，這杯就真的只收 1 塊。試算 API `/price` 也呼叫同一個函式，所以畫面上看到的價格和最後記下來的一定一樣。

**用 Google 登入認人，用自己的 JWT 管權限。**
登入時後端向 Google 驗證身分，第一次登入的人自動建立會員，再發一張 30 分鐘有效的 JWT 通行證；之後每個請求都帶著它，後端不用每次再問 Google。每張單、每一杯都記下 `owner_id`（是哪個會員建立的），結單和刪除時比對：本人或 `.env` 裡 `ADMIN_EMAILS` 名單上的管理者才放行，沒登入回 401，沒權限回 403。點單時顯示的名字可以自己改，但權限一律看帳號，改名字騙不過後端。

**操作紀錄另外存一張表。**
刪單會把整筆資料刪掉，事後查不到是誰刪的，所以另外建 `action_logs`，每次操作寫一筆「哪個帳號、做了什麼、對哪一筆、什麼時候」。紀錄和操作在同一次 commit 存進去，要嘛都成功、要嘛都不算。紀錄裡的訂單編號故意不設外鍵，單刪掉之後紀錄才留得下來。

**擋住用程式灌資料。**
登入擋得住陌生人，但擋不住已登入的人繞過網頁、直接呼叫 API 把資料庫塞滿。開單時店名必須是有菜單的店，同一種料不能加兩次，一張單最多 100 杯，首頁只列最新的 50 張單。會改資料的請求另外有次數限制：每 60 秒同一個 IP 最多 20 次、整個網站最多 200 次，超過回 429。

**後端和資料庫都放新加坡。**
Render 和 Neon 選同一個區域，查詢不用跨海，延遲比較低。同一份程式碼靠 `DATABASE_URL` 環境變數決定連本機的 Docker 資料庫還是 Neon，程式本身不用知道自己跑在哪裡。

## 在自己電腦跑起來

需要 Python、Docker Desktop、Git。

```bash
git clone https://github.com/elike143/drink_order.git
cd drink_order
cp .env.example .env              # 把 .env 裡的 change_me 換成自己的密碼

python -m venv venv
source venv/Scripts/activate      # macOS / Linux：source venv/bin/activate
pip install -r requirements.txt

docker compose up -d              # 啟動 PostgreSQL
uvicorn app.main:app --reload     # 第一次啟動會自動建表、寫入菜單
```

### 架自己的站要改的地方

後端的設定都在 `.env`（照 `.env.example` 填）。另外有兩個值寫在前端檔案裡，搜尋 `⚠` 就找得到：

| 檔案 | 要改什麼 |
| --- | --- |
| `.env` | `SECRET_KEY`、`GOOGLE_CLIENT_ID`、`ADMIN_EMAILS`（管理者的 Gmail，多個用逗號隔開） |
| `app/static/index.html` | `GOOGLE_CLIENT_ID`，跟 `.env` 填同一個 |
| `app/static/privacy.html` | 「刪除資料」的聯絡 email（兩處） |

`GOOGLE_CLIENT_ID` 要到 Google Cloud Console 建立「網頁應用程式」類型的 OAuth 用戶端，並把你的網址加進「已授權的 JavaScript 來源」。

打開 http://127.0.0.1:8000/ 是點餐頁，http://127.0.0.1:8000/docs 可以直接測試每支 API。

## 已知限制

- 次數限制的紀錄存在記憶體，只適用一個程序，伺服器重開就清空
- 用 `X-Forwarded-For` 認 IP，這個 header 可以偽造。全站上限能擋住灌資料，但有心人也能用它讓所有人一分鐘內都不能點單。現在已經有登入，下一步改成依帳號限制次數
- 用 `create_all` 建表：新增資料表會自動建立，但幫已經存在的表加欄位，要手動跑 `docs/SQL/` 裡的 SQL（本機和 Neon 都要）。下一步改用 Alembic
- 加料規則用 if 依店名分支，每多一家店就要改程式
- 還沒有自動測試，目前用 FastAPI 的 `TestClient` 寫臨時腳本手動驗證。下一步加 GitHub Actions，每次開 PR 自動跑 pytest
- 操作紀錄沒有管理介面，目前要用 SQL 查
- 使用者要求刪除資料時，目前要手動處理

## 更多細節

- [API 一覽](docs/api.md)
- [計價與點單規則](docs/pricing.md)：五十嵐、得正的加料價格，哪些點法會被拒絕
- [部署](docs/deployment.md)：Render 和 Neon 的設定、資安設定、資料表結構變更
