# 權限測試：確認「只有本人或管理者才能刪單」這條規則沒有被改壞


# 開一張五十嵐的單，確認成功（201），回傳訂單編號
def open_order(client) -> int:
    response = client.post("/orders", json={"shop_name": "五十嵐"})
    assert response.status_code == 201
    return response.json()["id"]


# Amy 開的單，Ben 來刪：要被擋下（403），而且單還在
def test_others_cannot_delete_my_order(client_and_login, users):
    client, login_as = client_and_login

    login_as(users["amy"])
    order_id = open_order(client)

    login_as(users["ben"])
    response = client.delete(f"/orders/{order_id}")
    assert response.status_code == 403
    assert response.json()["detail"] == "只有本人或管理者可以這樣做"

    assert client.get(f"/orders/{order_id}").status_code == 200


# Amy 開的單，Amy 自己刪：要成功（204），刪完再找就找不到（404）
def test_owner_can_delete_my_order(client_and_login, users):
    client, login_as = client_and_login

    login_as(users["amy"])
    order_id = open_order(client)

    response = client.delete(f"/orders/{order_id}")
    assert response.status_code == 204

    assert client.get(f"/orders/{order_id}").status_code == 404
