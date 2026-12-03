# 匯入需要的工具
# - logging：限流的儲存空間連不到時，在伺服器的紀錄裡留一行警告
# - os、load_dotenv：讀 .env 裡的 RATE_LIMIT_STORAGE_URI（次數記在哪裡）
# - limits：成熟的限流套件（slowapi 底層用的就是它），負責「記次數、算一分鐘內送了幾次」
#   - parse：把 "20/minute" 這種文字轉成限制規則
#   - storage_from_string：照網址決定次數記在哪裡，memory:// 是記憶體、redis:// 是 Redis
#   - MovingWindowRateLimiter：用「最近 60 秒」來算次數（滑動視窗），不會在整分鐘交界被多送一倍
# - HTTPException、Request：回傳 429 錯誤、讀取請求的來源 IP
import logging
import os

from dotenv import load_dotenv
from fastapi import HTTPException, Request
from limits import parse
from limits.storage import storage_from_string
from limits.strategies import MovingWindowRateLimiter

logger = logging.getLogger(__name__)

# 限流設定：每 60 秒內，同一個 IP 最多 20 次、整個網站加起來最多 200 次寫入
# 寫入指的是開單、點杯、結單、刪單、刪杯、登入，看資料的請求不受限制
PER_IP_LIMIT = parse("20/minute")
GLOBAL_LIMIT = parse("200/minute")

# 次數記在哪裡，由環境變數 RATE_LIMIT_STORAGE_URI 決定
# - 沒設定：memory://，記在這個程序的記憶體，重開就清空、多個程序各算各的；本機開發和測試用這個就夠
# - 正式環境：設成 Render Key Value（Redis）的網址，例如 redis://red-xxxx:6379，
#   次數存在 Redis，伺服器重開不會清空，開好幾個程序也共用同一份次數
# 建立時還不會真的連 Redis，第一次記次數時才連
load_dotenv()
STORAGE_URI = os.getenv("RATE_LIMIT_STORAGE_URI", "memory://")
storage = storage_from_string(STORAGE_URI)
limiter = MovingWindowRateLimiter(storage)


# 找出請求來自哪個 IP
# 部署在 Render 時，請求會先經過 Cloudflare 再到 Render 的代理，Cloudflare 會把真正的來源 IP 放在 CF-Connecting-IP
# 不用 X-Forwarded-For：Render 不會清掉使用者自己帶的 X-Forwarded-For，只會往後接，所以第一個可以被偽造，
# 最後一個又是 Cloudflare 機器的 IP，取哪一個都不對
# 本機直接連線沒有 CF-Connecting-IP，就用連線本身的 IP
# 全站上限仍然保留，萬一來源 IP 判斷失準，還有最後一道防線
def client_ip(request: Request) -> str:
    cf_ip = request.headers.get("cf-connecting-ip")
    if cf_ip:
        return cf_ip.strip()
    return request.client.host if request.client else "unknown"


# 給寫入的路由用 dependencies=[Depends(limit_writes)] 掛上
# 1. 先算這個 IP：hit 會「沒到上限就記一次並回 True，到上限就不記並回 False」
# 2. 這個 IP 沒超過，才算全站；全站滿了的話，這個 IP 剛剛那次已經記了，會多算一次，影響很小
# 3. 任一個回 False 就回 429 請對方等一下
# 4. Redis 連不到時（例如服務暫停）：放行這次並記一行警告，不讓整個網站因為限流壞掉而不能點飲料
#    Redis 套件丟的錯誤種類很多，所以這裡接 Exception
def limit_writes(request: Request) -> None:
    ip = client_ip(request)
    try:
        allowed = limiter.hit(PER_IP_LIMIT, "writes", "ip", ip) and limiter.hit(GLOBAL_LIMIT, "writes", "all")
    except Exception:
        logger.warning("限流的儲存空間連不到，這次先放行", exc_info=True)
        return
    if not allowed:
        raise HTTPException(status_code=429, detail="送出太頻繁了，請等一分鐘再試")
