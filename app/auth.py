
### authentication驗證身分和authorization授權

## 1 發證機
# 從保險箱拿出密鑰，訂好規則（用 HS256 蓋章、效期 30 分鐘）；
# 有人通過登入之後，就在通行證上寫「發給誰、幾點到期」，蓋好章交給他。
import jwt
from dotenv import load_dotenv
import os
from datetime import datetime, timedelta, timezone

## 2 登入櫃台
# 從保險箱拿出管理者名冊，把你送來的帳號密碼跟名冊逐字核對，比對時間固定，
# 別人量不出猜對了幾個字；兩項都對才放行，交給發證機發證，否則回 401。
import secrets

## 3 門口警衛
# 在結單、刪單的門口加一位警衛（等 Google 登入階段再改成管理者或開單的人，
# 檢查有沒有帶證、是不是真的、有沒有過期，三項都通過才放你進去，否則回 401。
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

## 4 Google 驗證處
# 用 Google 官方套件驗 Google 發的身分證，驗過才知道他是哪個 Google 帳號
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests

## 5 會員警衛
# 會員警衛要查名冊，所以要拿資料庫連線（Session、get_db）和會員資料表（User）
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User

# 打開 .env 這個保險箱，拿出密鑰；別人沒有這把鑰匙，就偽造不了通行證
load_dotenv()
SECRET_KEY = os.environ["SECRET_KEY"]

# 通行證的規則：用 HS256 這種方法簽名，效期 30 分鐘
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

## 1 
# 發通行證的機器：給它一個名字（例如 "admin"），它還你一張通行證
def create_access_token(sub: str) -> str:
    # 算出到期時間：現在加 30 分鐘
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    # 在通行證上寫「發給誰」和「幾點到期」
    payload = {"sub": sub, "exp": expire}
    # 用密鑰簽名，然後交出去
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM) 

## 2 
# 從保險箱拿出管理者名冊：帳號和密碼
ADMIN_USERNAME = os.environ["ADMIN_USERNAME"]
ADMIN_PASSWORD = os.environ["ADMIN_PASSWORD"]

# 櫃台人員翻名冊核對：帳號、密碼都對才回 True
# 用 compare_digest 不用 ==，比對時間固定，別人量不出猜對了幾個字
def check_admin(username: str, password: str) -> bool:
    username_ok = secrets.compare_digest(username.encode(), ADMIN_USERNAME.encode())
    password_ok = secrets.compare_digest(password.encode(), ADMIN_PASSWORD.encode())
    return username_ok and password_ok

## 3
# 從請求的 Authorization 便條裡，拿出 Bearer 後面的通行證
# auto_error=False：沒帶證時不要自己報錯，交給下面的警衛回中文訊息
bearer_scheme = HTTPBearer(auto_error=False)

# 門口的警衛：檢查有沒有帶證、證是不是真的、有沒有過期，都通過才回傳持證人
def get_current_admin(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> str:
    # 沒帶證：請他先去登入
    if credentials is None:
        raise HTTPException(status_code=401, detail="請先登入", headers={"WWW-Authenticate": "Bearer"})

    # 用同一把鑰匙驗章；過期和偽造分開回不同訊息，前端才知道要不要叫他重新登入
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="登入已過期，請重新登入", headers={"WWW-Authenticate": "Bearer"})
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="通行證無效", headers={"WWW-Authenticate": "Bearer"})

    # 驗過了，告訴後面的程式「是誰」
    return payload["sub"]

## 4
# 從保險箱拿出店家編號（Client ID）和管理者名單；名單轉成小寫的集合，比對時不分大小寫
GOOGLE_CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]
ADMIN_EMAILS = {e.strip().lower() for e in os.environ["ADMIN_EMAILS"].split(",") if e.strip()}

# Google 驗證處：章是 Google 蓋的、是發給這家店的、沒過期、email 有驗證過，才回傳身分證上的資料
def verify_google_token(credential: str) -> dict:
    try:
        info = id_token.verify_oauth2_token(credential, google_requests.Request(), GOOGLE_CLIENT_ID)
    except ValueError:
        raise HTTPException(status_code=401, detail="Google 登入驗證失敗")
    if not info.get("email_verified"):
        raise HTTPException(status_code=401, detail="這個 Google 帳號的 email 還沒驗證")
    return info

# 這個 email 在管理者名單上嗎
def is_admin(email: str) -> bool:
    return email.lower() in ADMIN_EMAILS

## 5
# 會員警衛：先請門口警衛驗證件，再拿證上的會員編號去名冊找人，找到才放行，並把「這個會員」交給後面的程式
def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    # 沿用門口警衛：沒帶證、證是假的、證過期，它都會直接回 401；通過就拿到 sub（證上寫的「發給誰」）
    sub = get_current_admin(credentials)

    # 用帳密登入拿到的舊通行證，sub 是 "ERIC" 這種名字而不是數字，不是 Google 會員，請他改用 Google 登入
    if not sub.isdigit():
        raise HTTPException(status_code=401, detail="請用 Google 登入", headers={"WWW-Authenticate": "Bearer"})

    # 用會員編號去名冊（users 表）找人；證是真的但人被刪了，也當作沒登入
    user = db.get(User, int(sub))
    if user is None:
        raise HTTPException(status_code=401, detail="找不到這個帳號，請重新登入", headers={"WWW-Authenticate": "Bearer"})
    return user

## 6 權限檢查
# 這筆資料是你開的／你點的，或你在管理者名單上，才放行；否則回 403
# 舊資料的 owner_id 是空的（None），不會等於任何人的編號，所以只有管理者能動
def require_owner_or_admin(owner_id: int | None, user: User) -> None:
    if owner_id == user.id or is_admin(user.email):
        return
    raise HTTPException(status_code=403, detail="只有本人或管理者可以這樣做")