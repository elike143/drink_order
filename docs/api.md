# API

`/docs` 互動式 API 文件只在環境變數 `ENABLE_DOCS=true` 時打開（本機開發用），正式環境沒設就是關閉，打開會回 404。


| 方法 | 路徑 | 說明 | 誰能用 | 成功 |
| --- | --- | --- | --- | --- |
| GET | `/` | 點餐網頁 | 所有人 | 200 |
| GET | `/shops` | 有菜單的店家清單 | 所有人 | 200 |
| GET | `/menu?shop=五十嵐` | 某家店的菜單 | 所有人 | 200 |
| GET | `/shop-rules?shop=得正` | 某家店可以加的料、固定冰塊的分類（網頁用它產生加料勾選框、鎖住冰塊） | 所有人 | 200 |
| GET | `/price?shop=&drink=&size=&toppings=` | 試算一杯的價格，只算不存 | 所有人 | 200 |
| POST | `/auth/google` | 送 Google 登入拿到的 `credential`，換回我們自己的 JWT 通行證；第一次登入會建立會員 | 所有人 | 200 |
| GET | `/orders` | 最新的 50 張訂單，由新到舊 | 已登入 | 200 |
| POST | `/orders` | 開一張新訂單，記下開單的人 | 已登入 | 201 |
| GET | `/orders/{order_id}` | 單張訂單 | 已登入 | 200 |
| DELETE | `/orders/{order_id}` | 刪除整張訂單和裡面的飲料 | 開單本人或管理者 | 204 |
| GET | `/orders/{order_id}/cups` | 某張訂單的所有飲料 | 已登入 | 200 |
| POST | `/orders/{order_id}/cups` | 點一杯飲料，記下點單的人 | 已登入 | 201 |
| DELETE | `/orders/{order_id}/cups/{cup_id}` | 刪除一杯；結單後不能刪 | 點單本人或管理者 | 204 |
| POST | `/orders/{order_id}/close` | 結單；已經結過的單不能再結 | 開單本人或管理者 | 200 |

「已登入」的路由要在請求標頭帶 `Authorization: Bearer <通行證>`，通行證 30 分鐘後過期。管理者是 `.env` 裡 `ADMIN_EMAILS` 名單上的 Google 帳號。開單、點杯、結單、刪單、刪杯都會在 `action_logs` 寫一筆操作紀錄。

常見錯誤：

- **401**：沒帶通行證、通行證是假的或已經過期，要重新用 Google 登入；`/auth/google` 驗證 Google 身分失敗也回 401
- **403**：已登入，但不是開單／點單本人，也不是管理者
- **404**：找不到訂單、這杯飲料、這家店的菜單或規則；試算 `/price` 時菜單上沒有這杯
- **400**：開單時店名不是有菜單的店；訂單已結單還要點、刪杯或再結一次；訂單已經滿 100 杯；點單時菜單上沒有這杯；規則不允許的點法（見 [計價與點單規則](pricing.md)）
- **422**：送來的欄位格式不對，例如甜度、冰塊不在允許的選項裡
- **429**：寫入太頻繁。登入、開單、點杯、結單、刪單、刪杯這些會改資料的路由，每 60 秒同一個 IP 最多 20 次、整個網站最多 200 次（`app/rate_limit.py`，用 `limits` 套件，正式環境次數存在 Redis），看資料的路由不受限制

需要訂單的路由（看單張訂單、看飲料、點一杯、結單、刪單、刪杯）都透過 `main.py` 的 `get_order` 找訂單，找不到統一回 404。

## 資料表

| 資料表 | 存什麼 | 重要欄位 |
| --- | --- | --- |
| `users` | 用 Google 登入過的會員 | `google_sub`（Google 帳號編號，不會變）、`email`、`name`（每次登入更新）、`created_at` |
| `orders` | 訂單 | `shop_name`、`created_at`（資料庫自動填入）、`is_open`、`owner_id`（外鍵 → `users.id`，開單的人；加這個欄位前的舊單是空的） |
| `cups` | 每一杯飲料 | `order_id`（外鍵 → `orders.id`）、`who_order`（畫面上顯示的名字，可自訂）、`drink_name`、`size`、`sugar`、`ice`、`toppings`（PostgreSQL 陣列）、`add`（備註）、`price`、`owner_id`（外鍵 → `users.id`，點單的人） |
| `action_logs` | 操作紀錄 | `user_id`（外鍵 → `users.id`）、`action`（`create_order`／`create_cup`／`close_order`／`delete_order`／`delete_cup`）、`order_id`、`cup_id`（都不設外鍵，資料刪掉後紀錄照樣留著）、`detail`（當下內容快照）、`created_at` |
| `menu_items` | 菜單 | `shop`、`category`、`name`、`price_m`、`price_l`、`hot_ok` |

