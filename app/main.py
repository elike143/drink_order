# 匯入需要的工具
# - FastAPI：建立 API；Depends：取得資料庫連線或共用的前置工作；Query：取得查詢參數
# - HTTPException：回傳錯誤訊息；StaticFiles：提供靜態檔案；FileResponse：回傳首頁的 HTML 檔
# - select：組 SQL 查詢；Session：資料庫連線的型別
# - Literal：限制查詢參數只能是幾個固定值；Sequence：唯讀的清單型別
# - Path：用檔案自己的位置算出資料夾路徑
# - os：讀環境變數 ENABLE_DOCS；asynccontextmanager：寫 lifespan（啟動和關閉時要做的事）
# - 專案自己的資料庫連線、資料表（models）、店家對應表與計價、冰塊檢查函式、資料格式（schemas）、寫入次數限制
import os
from collections.abc import Sequence
from contextlib import asynccontextmanager
from typing import Literal
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal, engine, get_db
from app.menus.menu_data import SHOPS, check_ice, cup_price, seed_menu
from app.models import Base, Cup, MenuItem, Order, User, ActionLog
from app.rate_limit import limit_writes

# 從 auth.py 借：發證機、會員警衛、權限檢查、Google 驗證處
from app.auth import create_access_token, get_current_user, require_owner_or_admin, verify_google_token
from app.schemas import CupCreate, CupOut, GoogleLoginIn, MenuItemOut, OrderCreate, OrderOut, ShopRulesOut, TokenOut


# 啟動時的準備工作，寫在 lifespan 裡：伺服器真的啟動時才做，光是 import main.py 不會連資料庫
# - 建立資料庫表格（已經存在的表不會被修改）
# - 把資料庫的菜單同步成 app/menus/ 裡的內容
# - yield 之前是啟動時做的事，yield 之後是關閉時做的事（目前沒有）
# 測試要用 with TestClient(app) 才會跑到這裡
@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_menu(db)
    yield


# 網頁檔所在的資料夾：從 main.py 自己的位置去找旁邊的 static，不管從哪個資料夾啟動都找得到
# __file__ 是 main.py 這個檔案的路徑，resolve() 換成完整路徑，parent 是它所在的 app 資料夾
STATIC_DIR = Path(__file__).resolve().parent / "static"

# API 文件頁（/docs、/redoc、/openapi.json）預設關閉，正式環境的人就看不到完整的 API 清單
# 本機開發在 .env 寫 ENABLE_DOCS=true 才打開；None 代表不提供這個網址（回 404）
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "").lower() == "true"

# 建立名叫 Drink Order API 的 app，啟動時跑 lifespan；網址 /static 開頭的請求都去 app/static 資料夾找檔案
app = FastAPI(
    title="Drink Order API",
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url="/redoc" if ENABLE_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR, html=True), name="static")

# 數量上限，避免有人用程式灌資料把資料庫塞滿
# - ORDER_LIST_LIMIT：GET /orders 最多回傳最新的幾張單
# - MAX_CUPS_PER_ORDER：一張單最多幾杯
ORDER_LIST_LIMIT = 50
MAX_CUPS_PER_ORDER = 100


# ---------- 共用函式 ----------

# 依網址上的 order_id 找訂單，找不到回 404
# 需要訂單的路由用 Depends(get_order) 共用這段；同一個請求裡的 Depends(get_db) 會拿到同一個連線
def get_order(order_id: int, db: Session = Depends(get_db)) -> Order:
    order = db.get(Order, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="找不到這張訂單")
    return order


# 用 cup_price 計算一杯的價格（飲料價格加上加料）
# 規則不允許時（例如只有 M 杯卻點 L、得正點波霸）cup_price 會丟 ValueError，這裡轉成 400 和原因
# toppings 用 Sequence[str]：只讀不改，所以 list[str] 和 CupCreate 的加料清單（list[Literal[...]]）都能傳進來
# 同一種料重複出現（例如送 1000 個珍珠）也回 400
def calc_price(item: MenuItem, size: str, toppings: Sequence[str]) -> int:
    if len(toppings) != len(set(toppings)):
        raise HTTPException(status_code=400, detail="同一種加料只能加一次")
    try:
        return cup_price(item, size, toppings)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------- 頁面 ----------

# 首頁：不用查資料庫，直接把網頁送給瀏覽器
@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "index.html")


# ---------- 菜單 ----------

# 看有哪些店家可以選：從菜單表拿出所有店名，去掉重複、照名字排序，例如 ["五十嵐", "得正"]
@app.get("/shops", response_model=list[str])
def list_shops(db: Session = Depends(get_db)):
    return db.scalars(select(MenuItem.shop).distinct().order_by(MenuItem.shop)).all()


# 看某家店的菜單，例如 /menu?shop=五十嵐
# 只拿這家店的品項並照菜單順序排列；這家店沒有菜單就回 404
@app.get("/menu", response_model=list[MenuItemOut])
def list_menu(shop: str, db: Session = Depends(get_db)):
    items = db.scalars(select(MenuItem).where(MenuItem.shop == shop).order_by(MenuItem.id)).all()
    if not items:
        raise HTTPException(status_code=404, detail="找不到這家店的菜單")
    return items


# 看某家店的點單規則，例如 /shop-rules?shop=得正
# 回傳可以加的料、固定冰塊的分類，都從 app/menus/ 裡這家店的檔案拿，前端不用再自己寫一份；沒有這家店回 404
@app.get("/shop-rules", response_model=ShopRulesOut)
def get_shop_rules(shop: str):
    rules = SHOPS.get(shop)
    if rules is None:
        raise HTTPException(status_code=404, detail="找不到這家店")
    return ShopRulesOut(toppings=rules.TOPPINGS, fixed_ice=rules.FIXED_ICE)


# 試算一杯飲料多少錢，例如 /price?shop=五十嵐&drink=珍珠奶茶&size=L&toppings=布丁
# - toppings 在網址裡可以重複出現，代表多種加料
# - 用店名和品名找出這杯飲料，菜單上沒有就回 404
# - 和新增一杯用同一個 calc_price 計價，規則不允許時回 400 和原因
@app.get("/price")
def get_price(
    shop: str,
    drink: str,
    size: Literal["M", "L"],
    toppings: list[str] = Query(default=[]),
    db: Session = Depends(get_db),
):
    item = db.scalar(select(MenuItem).where(MenuItem.shop == shop, MenuItem.name == drink))
    if item is None:
        raise HTTPException(status_code=404, detail="菜單上沒有這杯飲料")
    return {"price": calc_price(item, size, toppings)}


# ---------- 訂單 ----------

# 看最新的訂單：依編號由新到舊，最多 ORDER_LIST_LIMIT 張，避免訂單越來越多時一次回傳全部
# scalars() 把每一筆資料轉成 Order 物件，all() 全部放進 list，再由 OrderOut 決定回傳格式
@app.get("/orders", response_model=list[OrderOut],dependencies=[Depends(get_current_user)])
def list_orders(db: Session = Depends(get_db)):
    return db.scalars(select(Order).order_by(Order.id.desc()).limit(ORDER_LIST_LIMIT)).all()


# 看單張訂單：找不到回 404；訂單頁用它，所以不在最新清單裡的舊訂單也打得開
@app.get("/orders/{order_id}", response_model=OrderOut,dependencies=[Depends(get_current_user)])
def read_order(order: Order = Depends(get_order)):
    return order


# 開一張新訂單，成功回 201，並回傳含 id 和開單時間的訂單
# 店名必須是 SHOPS 裡有的店，否則回 400，避免繞過前端開出點不了任何飲料的空單（例如「麥當勞」）
# 寫入的路由都掛上 limit_writes，送太頻繁回 429
@app.post("/orders", response_model=OrderOut, status_code=201, dependencies=[Depends(limit_writes)])
def create_order(data: OrderCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if data.shop_name not in SHOPS:
        raise HTTPException(status_code=400, detail="沒有這家店的菜單")
    # 前端送來的店名，加上「是誰開的」，先放進暫存
    order = Order(**data.model_dump(), owner_id=user.id)
    db.add(order)
    # flush：先送進資料庫換到訂單編號，但還沒正式存檔；紀錄要用這個編號
    db.flush()
    log_action(db, user, "create_order", order.id, detail=order.shop_name)
    # 訂單和紀錄一起存檔，再重新讀一次，拿到資料庫填的開單時間
    db.commit()
    db.refresh(order)
    return order

# 操作紀錄：只放進暫存，跟著同一次 commit 一起存檔，操作和紀錄要嘛都成功、要嘛都不算
def log_action(db: Session, user: User, action: str, order_id: int, cup_id: int | None = None, detail: str | None = None) -> None:
    db.add(ActionLog(user_id=user.id, action=action, order_id=order_id, cup_id=cup_id, detail=detail))

# 結單：要登入（401），而且是開單的人或管理者（403）；找不到訂單回 404；已經結過單回 400
@app.post("/orders/{order_id}/close", response_model=OrderOut, dependencies=[Depends(limit_writes)])
def close_order(order: Order = Depends(get_order), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # 拿這張單的開單人，跟現在登入的人比對
    require_owner_or_admin(order.owner_id, user)
    # 已經結單就不要再結一次，否則操作紀錄會多一筆假的「結單」
    if not order.is_open:
        raise HTTPException(status_code=400, detail="這張訂單已經結單了")
    order.is_open = False
    # 記下誰結了哪張單
    log_action(db, user, "close_order", order.id, detail=order.shop_name)
    # 結單和紀錄一起存檔，再重新讀一次訂單
    db.commit()
    db.refresh(order)
    return order


# 刪除整張訂單：要登入（401），而且是開單的人或管理者（403）；找不到回 404
# 先把這張單裡的每一杯標記刪除（否則外鍵會擋住刪除訂單），再標記訂單本身，最後一次 commit 真正刪掉，回 204
@app.delete("/orders/{order_id}", status_code=204, dependencies=[Depends(limit_writes)])
def delete_order(order: Order = Depends(get_order), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # 拿這張單的開單人，跟現在登入的人比對；不是本人也不是管理者就回 403，下面不會執行
    require_owner_or_admin(order.owner_id, user)
    # 刪之前先拍快照：哪家店、有幾杯，因為刪掉之後就查不到了
    log_action(db, user, "delete_order", order.id, detail=f"{order.shop_name}，{len(order.cups)} 杯")
    for cup in order.cups:
        db.delete(cup)
    db.delete(order)
    db.commit()


## 4
# Google 登入櫃台：驗過 Google 身分證，用 sub 在會員名冊找人，沒有就新增，最後發我們自己的通行證
@app.post("/auth/google", response_model=TokenOut, dependencies=[Depends(limit_writes)])
def google_login(data: GoogleLoginIn, db: Session = Depends(get_db)):
    info = verify_google_token(data.credential)

    # 用 Google 帳號的固定編號找人；第一次來就建一筆，來過的就更新 email 和名字（可能改過）
    user = db.scalar(select(User).where(User.google_sub == info["sub"]))
    if user is None:
        user = User(google_sub=info["sub"], email=info["email"], name=info.get("name", info["email"]))
    else:
        user.email = info["email"]
        user.name = info.get("name", info["email"])
    # 存進會員名冊，再重新讀一次，拿到資料庫產生的會員編號
    db.add(user)
    db.commit()
    db.refresh(user)

    # 發我們自己的通行證，sub 寫會員編號（轉成文字，JWT 規定 sub 要是字串）
    return TokenOut(access_token=create_access_token(str(user.id)))


# ---------- 飲料 ----------

# 看某張訂單裡的所有飲料：找不到訂單回 404，找到就回傳它底下的每一杯
@app.get("/orders/{order_id}/cups", response_model=list[CupOut],dependencies=[Depends(get_current_user)])
def list_cups_in_order(order: Order = Depends(get_order)):
    return order.cups


# 新增一杯飲料，成功回 201
# 1. 找不到訂單回 404；訂單已經結單、或已經滿 MAX_CUPS_PER_ORDER 杯回 400
# 2. 在這家店的菜單裡找這杯飲料，菜單上沒有就回 400
# 3. 冰塊規則交給 check_ice：菜單標 ◆ 的飲料不能做熱飲、固定冰塊的分類（例如得正奶蓋固定少冰），不行回 400
#    哪些分類固定什麼冰塊寫在 app/menus/ 各家店的 FIXED_ICE，這裡不寫死店家規則
# 4. 價格只信任後端，由 calc_price 計算，規則不允許（包含同一種料重複）時回 400 和原因
# 5. 前端資料加上算好的價格和訂單編號存進資料庫
@app.post("/orders/{order_id}/cups", response_model=CupOut, status_code=201, dependencies=[Depends(limit_writes)])
def create_cup(data: CupCreate, order: Order = Depends(get_order), db: Session = Depends(get_db),user: User = Depends(get_current_user)):
    if not order.is_open:
        raise HTTPException(status_code=400, detail="這張訂單已經關閉，不能再點")
    if len(order.cups) >= MAX_CUPS_PER_ORDER:
        raise HTTPException(status_code=400, detail=f"一張單最多 {MAX_CUPS_PER_ORDER} 杯")

    item = db.scalar(select(MenuItem).where(MenuItem.shop == order.shop_name, MenuItem.name == data.drink_name))
    if item is None:
        raise HTTPException(status_code=400, detail="菜單上沒有這杯飲料")

    # check_ice 不允許時丟 ValueError，這裡轉成 400 和原因
    try:
        check_ice(item, data.ice)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    price = calc_price(item, data.size, data.toppings)
    # 前端資料加上算好的價格、訂單編號、點單的人，先放進暫存
    cup = Cup(**data.model_dump(), price=price, order_id=order.id, owner_id=user.id)
    db.add(cup)
    # flush：先送進資料庫換到這杯的編號，紀錄要用
    db.flush()
    log_action(db, user, "create_cup", order.id, cup.id, detail=f"{cup.who_order} 的 {cup.drink_name}")
    # 這杯和紀錄一起存檔，再重新讀一次
    db.commit()
    db.refresh(cup)
    return cup


# 刪除一杯：要登入，而且是點這杯的人或管理者，已經結單就不能刪
# 找訂單交給 get_order，跟其他路由一樣：找不到就回 404「找不到這張訂單」
@app.delete("/orders/{order_id}/cups/{cup_id}", status_code=204, dependencies=[Depends(limit_writes)])
def delete_cup(cup_id: int, user: User = Depends(get_current_user), order: Order = Depends(get_order), db: Session = Depends(get_db)):
    # 找這一杯，而且要確定它是這張單的，不然回 404
    cup = db.get(Cup, cup_id)
    if not cup or cup.order_id != order.id:
        raise HTTPException(status_code=404, detail="找不到這杯飲料")
    # 先確定這杯存在，才能拿它的 owner_id 來比對
    require_owner_or_admin(cup.owner_id, user)
    # 訂單已經由 get_order 找好了，這裡只要看還在不在收單
    if not order.is_open:
        raise HTTPException(status_code=400, detail="已經結單，不能刪除")
    # 記下誰刪了哪一杯；下面的 commit 會把刪杯和紀錄一起存進去
    log_action(db, user, "delete_cup", order.id, cup_id, detail=f"{cup.who_order} 的 {cup.drink_name}")
    db.delete(cup)
    db.commit()