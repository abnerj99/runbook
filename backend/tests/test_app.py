def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "Ok"}


def test_list_users_empty(client):
    response = client.get("/users")
    assert response.status_code == 200
    assert response.json() == []


def test_list_users_excludes_passwords(client, user, other_user):
    response = client.get("/users")
    assert response.status_code == 200
    users = response.json()
    assert {item["email"] for item in users} == {user.email, other_user.email}
    for item in users:
        assert "password_hash" not in item
        assert "password" not in item
        assert item["is_active"] is True
