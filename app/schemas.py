# 匯入定義資料格式需要的工具
# - Literal：限制「只能是這幾個值」；Annotated：在型別上加條件，例如清單裡每個字串的長度
# - BaseModel：Pydantic 資料格式的父類別；Field：設定檢查條件；ConfigDict：設定模型行為
# - datetime：處理時間
from typing import Annotated, Literal
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict


## 2
# 登入成功領到的單子：通行證本身，加上它的種類
class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"

## 4
# 用 Google 登入時送來的資料：前端從 Google 拿到的身分證，Google 把它叫做 credential
class GoogleLoginIn(BaseModel):
    credential: str = Field(min_length=1)

## 1 
# 開單時送來的資料格式
# - shop_name：店家名，必填，1～50 個字（不能空白）
class OrderCreate(BaseModel):
    shop_name: str = Field(min_length=1, max_length=50)

# API 回傳訂單的格式：繼承 OrderCreate，再加上 id、開單時間、是否收單
# from_attributes=True 允許直接從資料庫的 Order 物件取值
class OrderOut(OrderCreate):
    id: int
    created_at: datetime
    is_open: bool
    model_config = ConfigDict(from_attributes=True)

# 點一杯時送來的資料格式，送不符合的值會被拒絕（422）
# - toppings：加料，可複選，最多 10 個、每個最多 10 個字；不在這裡列出有哪些料，
#   哪家店能加什麼由 app/menus/ 裡各家店的 topping_price 檢查，沒有的料回 400
# 前端送來的 price 不在這裡，會被忽略，價格一律由後端計算
class CupCreate(BaseModel):
    who_order: str = Field(min_length=1, max_length=10)
    drink_name: str = Field(min_length=1, max_length=100)
    ice: Literal["正常冰", "少冰", "去冰", "熱飲"]
    sugar: Literal["正常", "9分", "少糖", "半糖", "微糖", "無糖"]
    size: Literal["M", "L"]
    add: str | None = Field(default=None, max_length=100)
    toppings: list[Annotated[str, Field(max_length=10)]] = Field(default=[], max_length=10)

# API 回傳每一杯飲料的格式：繼承 CupCreate，再加上 id、所屬訂單、後端算好的價格
# from_attributes=True 允許直接從資料庫的 Cup 物件取值
class CupOut(CupCreate):
    id: int
    order_id: int
    price: int
    model_config = ConfigDict(from_attributes=True)

# API 回傳菜單品項的格式：編號、店名、分類、品名、M／L 價格（L 可能沒有）、可不可以做熱飲
# from_attributes=True 允許直接從資料庫的 MenuItem 物件取值
class MenuItemOut(BaseModel):
    id: int
    shop: str
    category: str
    name: str
    price_m: int
    price_l: int | None
    hot_ok: bool
    model_config = ConfigDict(from_attributes=True)

# GET /shop-rules 回傳某家店的點單規則，前端照著產生加料勾選框、鎖住冰塊
# - toppings：可以加的料，照畫面顯示的順序
# - fixed_ice：固定冰塊的分類，分類 → 只能選的冰塊，例如 {"Cheese MILK FOAM": "少冰"}
class ShopRulesOut(BaseModel):
    toppings: list[str]
    fixed_ice: dict[str, str]
