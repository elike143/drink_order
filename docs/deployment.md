# 部署

## 架構

```mermaid
flowchart LR
    A[瀏覽器<br>index.html] -- JSON --> B[FastAPI<br>main.py]
    B -- 檢查送進來的資料 --> C[schemas.py<br>Pydantic]
    B -- 菜單與計價規則 --> D[menus/menu_data.py]
    B -- SQLAlchemy --> E[(PostgreSQL)]
```

| 環境 | 後端跑在哪 | 資料庫 | 設定從哪來 |
| --- | --- | --- | --- |
| 開發 | 自己電腦的 uvicorn | Docker 容器 | `.env` 檔 |
| 正式 | Render | Neon | Render 後台的環境變數 |

同一份程式碼，靠環境變數切換連到哪個資料庫，程式本身不用知道自己跑在哪個環境。


## Render 與 Neon

正式環境：Render 跑後端，Neon 放資料庫。部署不需要改程式碼，只要在 Render 設定環境變數。

| Render 設定 | 值 |
| --- | --- |
| Branch | `main` |
| Region | Singapore（跟 Neon 同一區，查詢延遲最低） |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` |

| 環境變數 | 說明 |
| --- | --- |
| `DATABASE_URL` | Neon 的連線網址，開頭要從 `postgresql://` 改成 `postgresql+psycopg://`（專案用的是 psycopg 3） |
| `PYTHON_VERSION` | 跟本機開發用的版本一致 |
| `SECRET_KEY` | 簽 JWT 通行證用的鑰匙，用 `python -c "import secrets; print(secrets.token_hex(32))"` 產生；跟本機的值不要一樣 |
| `GOOGLE_CLIENT_ID` | Google 登入的用戶端編號，跟 `app/static/index.html` 裡的同一個 |
| `ADMIN_EMAILS` | 管理者的 Gmail，多個用逗號隔開 |
| `RATE_LIMIT_STORAGE_URI` | 選填。限流次數存在哪裡，設成 Render Key Value（Redis）的內部網址，例如 `redis://red-xxxx:6379`；沒設就存在記憶體（重開清空、多個程序各算各的） |
| `ENABLE_DOCS` | 選填。正式環境不要設，`/docs` 就是關閉的；本機 `.env` 寫 `true` |

上面必填的少設任何一個，程式啟動時就會因為讀不到而當掉。Render 的網址也要加進 Google OAuth 用戶端的「已授權的 JavaScript 來源」，否則登入按鈕會報錯。

伺服器啟動時（`main.py` 的 `lifespan`，光是 import 不會）會自動建表，並把資料庫的菜單同步成 `app/menus/` 裡的內容（新增、更新價格、刪掉檔案裡已經沒有的品項），所以第一次部署不用另外初始化資料庫，之後改菜單也只要重新部署。


## 專案結構

```
drink_order/
├── app/
│   ├── main.py          # API 路由，加上共用的 get_order、calc_price、log_action
│   ├── models.py        # 資料表定義（SQLAlchemy）
│   ├── schemas.py       # 送進來、送出去的資料格式（Pydantic）
│   ├── database.py      # 資料庫連線設定
│   ├── rate_limit.py    # 限制寫入次數（每個 IP、整個網站），用 limits 套件
│   ├── menus/
│   │   ├── menu_data.py # 店名對應表 SHOPS、啟動時同步菜單、冰塊檢查、整杯計價
│   │   ├── fifty_lan.py # 五十嵐菜單、加料、加料價格
│   │   └── de_zheng.py  # 得正菜單、加料、加料價格、固定冰塊
│   └── static/
│       └── index.html   # 點餐網頁
├── docker-compose.yml   # PostgreSQL 容器設定
├── requirements.txt     # 直接用到的 Python 套件（含 TestClient 需要的 httpx）
└── .env.example         # 環境變數範本（真正的 .env 不進版本控制）
```


## 資安設定

- **價格只信任後端**：前端送來的價格一律重算
- **參數化查詢**：所有查詢都透過 SQLAlchemy ORM，避免 SQL injection
- **資料驗證**：店名必須是有菜單的店；甜度、冰塊、尺寸、加料用 Pydantic 的 `Literal` 限制合法值，同一種料不能重複
- **限制寫入次數**：會改資料的請求每 60 秒同一個 IP 最多 20 次、整個網站最多 200 次，超過回 429；用 `limits` 套件（slowapi 底層用的就是它）算次數，設了 `RATE_LIMIT_STORAGE_URI` 就存在 Redis，伺服器重開不會清空、多個程序共用；Redis 連不到時放行並在紀錄留警告，不讓整個網站不能點單。來源 IP 看 Cloudflare 加上的 `CF-Connecting-IP`：Render 前面有一層 Cloudflare，而 Render 不會清掉使用者自己帶的 `X-Forwarded-For`、只會往後接，所以 `X-Forwarded-For` 的第一個可以偽造、最後一個是 Cloudflare 的 IP，都不能用
- **數量上限**：一張單最多 100 杯，`GET /orders` 只回傳最新的 50 張，避免被灌資料後拖垮資料庫和網頁
- **機密不進版控**：資料庫密碼放在 `.env`，已列入 `.gitignore`
- **開發和正式環境分開**：兩邊的資料庫密碼不同；正式環境的密碼只存在 Render 後台
- **設定缺了就不啟動**：用 `os.environ["..."]` 讀設定，少了必要的環境變數會直接啟動失敗，不會帶著錯誤設定上線
- **資料庫只開放本機**：Docker 只綁定 `127.0.0.1:5432`


## 資料表結構變更（要手動執行）

啟動時的 `create_all` 只會建立還不存在的表，不會修改已經存在的表。所以改了 `models.py` 的索引或限制之後，已經在跑的資料庫（本機 Docker、正式環境 Neon）要手動執行 SQL；全新的資料庫則會直接照新的定義建立。

**cups.order_id 索引、menu_items (shop, name) 唯一限制**

```sql
CREATE INDEX IF NOT EXISTS ix_cups_order_id ON cups (order_id);
ALTER TABLE menu_items ADD CONSTRAINT menu_items_shop_name_key UNIQUE (shop, name);
DROP INDEX IF EXISTS ix_menu_items_shop;
```

如果資料庫裡已經有同店同名的重複品項，第二句會失敗，要先刪掉重複的那筆再執行。
