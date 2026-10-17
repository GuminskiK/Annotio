def test_create_api_key(authenticated_client):

    response = authenticated_client.post(
        "/apikeys",
        json={"name": "MyKey"},

    )

    assert response.status_code == 201
    assert "key" in response.json()

def test_delete_api_key(authenticated_client):

    create_response = authenticated_client.post("/apikeys", json={"name": "MyKey"})
    key_id = create_response.json()["id"]

    response = authenticated_client.delete(
        f"/apikeys/{key_id}"
    )

    assert response.status_code == 200
    assert response.json() == {"message": "api key revoked"}

def test_get_my_keys(authenticated_client):

    authenticated_client.post("/apikeys", json={"name": "MyKey"})

    response = authenticated_client.get("/apikeys/me")

    assert response.status_code == 200
    assert "key_hint" in response.json()[0]
