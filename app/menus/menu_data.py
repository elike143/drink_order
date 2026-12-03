# 匯入需要的工具
# - select：組查詢；Session：資料庫連線的型別標註；MenuItem：菜單品項的資料表
# - 各家店的檔案：每個檔案都有同樣四樣東西
#   - MENU：菜單，每一筆是 (分類, 品名, M 價格, L 價格, 可不可以做熱飲)
#   - TOPPINGS：可以加的料
#   - FIXED_ICE：固定冰塊的分類，分類 → 只能選的冰塊
#   - topping_price(分類, 品名, 杯型, 加料清單)：加料多少錢，沒有的料丟 ValueError
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import MenuItem
from app.menus import de_zheng, fifty_lan

# 店名 → 這家店的檔案，對應只寫在這裡一次
# 新增一家店：在 app/menus/ 照上面四樣東西寫一個新檔案，再在這裡加一行，其他地方都不用改
SHOPS = {"五十嵐": fifty_lan, "得正": de_zheng}

# 讓資料庫的菜單跟 SHOPS 裡每一家店一致，一家店一家店處理：
# 1. 先把資料庫裡這家店的品項全部拿出來，做成「品名 → MenuItem」的字典
# 2. 檔案裡的品項一筆一筆看（c 分類、n 品名、m M 價、l L 價、h 能不能熱飲），並記下出現過的品名
#    - 資料庫沒有同名的：新增
#    - 資料庫已經有：更新分類、M／L 價格（L 可能是 None）、能不能熱飲
# 3. 資料庫裡有、但檔案裡已經沒有的品名：從資料庫刪掉
# 4. 所有店都處理完才一次 commit，中途出錯就整批不存
def seed_menu(db: Session) -> None:
    for shop, rules in SHOPS.items():
        existing = {
            item.name: item
            for item in db.scalars(select(MenuItem).where(MenuItem.shop == shop))
        }
        names_in_file = set()
        for c, n, m, l, h in rules.MENU:
            names_in_file.add(n)
            item = existing.get(n)
            if item is None:
                db.add(MenuItem(shop=shop, category=c, name=n, price_m=m, price_l=l, hot_ok=h))
            else:
                item.category = c
                item.price_m = m
                item.price_l = l
                item.hot_ok = h
        for name, item in existing.items():
            if name not in names_in_file:
                db.delete(item)
    db.commit()


# 檢查這杯的冰塊能不能這樣點，不行就丟 ValueError（由路由轉成 400）
# - 菜單標 ◆ 的飲料（hot_ok 是 False）不能做熱飲
# - 這家店的 FIXED_ICE 有這個分類，就只能選它規定的冰塊，例如得正的奶蓋系列固定少冰
def check_ice(item: MenuItem, ice: str) -> None:
    if ice == "熱飲" and not item.hot_ok:
        raise ValueError("這杯飲料不建議做熱飲")
    fixed = SHOPS[item.shop].FIXED_ICE.get(item.category)
    if fixed is not None and ice != fixed:
        raise ValueError(f"這個系列固定{fixed}")


# 一杯的總價（菜單品項、杯型、加料清單），新增一杯和試算價格都用它
# - 點 L：用 L 價格，這杯沒有 L 價格就丟 ValueError（由路由轉成 400）
# - 點 M：用 M 價格
# - 最後加上加料價格：用品項的店名找到那家店的 topping_price 來算
def cup_price(item: MenuItem, size: str, toppings: Sequence[str]) -> int:
    if size == "L":
        if item.price_l is None:
            raise ValueError(f"{item.name}只有 M 杯")
        base = item.price_l
    else:
        base = item.price_m
    return base + SHOPS[item.shop].topping_price(item.category, item.name, size, toppings)
