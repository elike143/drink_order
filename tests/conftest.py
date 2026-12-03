# 測試共用的準備工作：換成測試專用的資料庫、準備兩個測試會員、把「檢查登入」換成假的
import os
from pathlib import Path

from dotenv import dotenv_values

# 從 .env 拿開發用的連線網址，只把最後的資料庫名稱換成 drinks_test，測試資料就不會混進開發資料
# 一定要在 import app 之前設定：database.py 一被 import 就會照 DATABASE_URL 連線
# load_dotenv() 不會蓋掉已經設定好的環境變數，所以這裡設定的測試網址會被留下來
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
dev_url = dotenv_values(ENV_FILE)["DATABASE_URL"]
os.environ["DATABASE_URL"] = dev_url.rsplit("/", 1)[0] + "/drinks_test"

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import SessionLocal, get_db
from app.main import app
from app.models import User


# 在測試資料庫找這個會員，沒有就建一個，回傳會員編號
# 用 google_sub 找，所以測試跑幾次都只會有同一個會員，不會越建越多
def get_or_create_user(db: Session, google_sub: str, email: str, name: str) -> int:
    user = db.scalar(select(User).where(User.google_sub == google_sub))
    if user is None:
        user = User(google_sub=google_sub, email=email, name=name)
        db.add(user)
        db.commit()
        db.refresh(user)
    return user.id


# 兩個測試會員：Amy 和 Ben，都不在 ADMIN_EMAILS 裡，所以都不是管理者
@pytest.fixture
def users() -> dict[str, int]:
    with SessionLocal() as db:
        return {
            "amy": get_or_create_user(db, "test-amy", "amy@test.local", "Amy"),
            "ben": get_or_create_user(db, "test-ben", "ben@test.local", "Ben"),
        }


# 假的登入：不用真的按 Google 登入，用 login_as(會員編號) 決定「現在是誰」
# dependency_overrides 是 FastAPI 提供的換人機制：路由要 get_current_user 時，改給 fake_current_user 的結果
# 測試結束後清掉替換，不影響其他測試
@pytest.fixture
def client_and_login():
    current = {"user_id": None}

    def fake_current_user(db: Session = Depends(get_db)) -> User:
        return db.get(User, current["user_id"])

    def login_as(user_id: int) -> None:
        current["user_id"] = user_id

    app.dependency_overrides[get_current_user] = fake_current_user
    yield TestClient(app), login_as
    app.dependency_overrides.clear()
