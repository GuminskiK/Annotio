from typing import get_args
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from src.app.deps.users import CurrentUser
from src.app.main import app
from src.app.modules.auth.models.APIKeys import APIKey
from src.app.modules.auth.models.CurrentUserContext import CurrentUserContext
from src.app.modules.auth.models.Users import Role
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.tasks.models.AssignmentResponseFile import AssignmentResponseFile
from src.app.modules.tasks.models.FileUpload import FileUploadSession
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment, TaskAssignmentStatus
from tests.conf_and_utils.variables_and_payloads import campaign_payload, task_payload


def test_create_api_key(requester_client):

    response = requester_client.post(
        "/apikeys",
        json={"name": "MyKey"},

    )

    assert response.status_code == 201
    assert "key" in response.json()
    assert response.headers["cache-control"] == "no-store"

def test_delete_api_key(requester_client):

    create_response = requester_client.post("/apikeys", json={"name": "MyKey"})
    key_id = create_response.json()["id"]

    response = requester_client.delete(
        f"/apikeys/{key_id}"
    )

    assert response.status_code == 200
    assert response.json() == {"message": "api key revoked"}

def test_get_my_keys(requester_client):

    created = requester_client.post("/apikeys", json={"name": "MyKey"}).json()

    response = requester_client.get("/apikeys/me")

    assert response.status_code == 200
    assert "key_hint" in response.json()[0]
    assert created["key"] not in response.text


@pytest.fixture
def api_key_client(requester_client, client):
    response = requester_client.post("/apikeys", json={"name": "integration"})
    assert response.status_code == 201
    client.headers.update({"X-API-Key": response.json()["key"]})
    return client


@pytest.mark.asyncio
async def test_only_non_admin_requesters_can_create_keys(
    authenticated_client, requester_client, requester_user, db_session
):
    assert authenticated_client.post("/apikeys", json={"name": "worker"}).status_code == 403
    requester_user.is_superuser = True
    db_session.add(requester_user)
    await db_session.commit()
    assert requester_client.post("/apikeys", json={"name": "admin"}).status_code == 403


@pytest.mark.asyncio
async def test_api_key_create_edit_and_export_own_results(
    api_key_client, requester_client, authenticated_client, user, db_session
):
    campaign_response = api_key_client.post("/campaigns", json=campaign_payload())
    assert campaign_response.status_code == 201
    campaign_id = campaign_response.json()["id"]
    task_response = api_key_client.post(
        "/tasks", json=task_payload(campaign_id, required_assignments=1)
    )
    assert task_response.status_code == 201
    bulk = api_key_client.post(
        "/tasks/bulk",
        json={**task_payload(campaign_id, task_content_type="image"), "file_count": 2},
    )
    assert bulk.status_code == 201
    assert len(bulk.json()) == 2
    task_id = task_response.json()["id"]
    edit = api_key_client.patch(f"/tasks/{task_id}", json={"reward": "1.25"})
    assert edit.status_code == 200
    assert float(edit.json()["reward"]) == 1.25

    requester_role = authenticated_client.patch(
        "/users/me/access",
        json={"role": "requester"},
    )
    assert requester_role.status_code == 200

    other_campaign = authenticated_client.post("/campaigns", json=campaign_payload())
    assert other_campaign.status_code == 201
    assert api_key_client.post(
        "/tasks", json=task_payload(other_campaign.json()["id"])
    ).status_code == 404
    assert api_key_client.get(f"/export/campaign/{other_campaign.json()['id']}").status_code == 404
    assert api_key_client.get(f"/stats/campaign/{other_campaign.json()['id']}").status_code == 404

    campaign = await db_session.get(Campaign, UUID(campaign_id))
    campaign.status = CampaignStatus.ACTIVE
    db_session.add(campaign)
    assignment = TaskAssignment(
        task_id=UUID(task_id), worker_id=user.id,
        status=TaskAssignmentStatus.ACCEPTED, result_data_json={"answer": "result"},
    )
    db_session.add(assignment)
    await db_session.commit()

    for path in (f"/export/task/{task_id}", f"/export/campaign/{campaign_id}"):
        response = api_key_client.get(path)
        assert response.status_code == 200
        assert "result" in response.text
    assert api_key_client.get(f"/stats/task/{task_id}").status_code == 200
    assert api_key_client.get(f"/stats/campaign/{campaign_id}").status_code == 200
    assert api_key_client.patch(f"/tasks/{task_id}", json={"reward": "9.00"}).status_code == 400
    assert requester_client.patch(f"/tasks/{task_id}", json={"reward": "9.00"}).status_code == 400


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/users/me"),
        ("PATCH", "/users/me"),
        ("POST", "/apikeys"),
        ("GET", "/apikeys/me"),
        ("POST", "/2fa/setup"),
        ("GET", "/wallet"),
        ("POST", "/payment-operations"),
        ("GET", "/users"),
        ("POST", "/task_assignments/reserve"),
        ("PATCH", "/campaigns/00000000-0000-0000-0000-000000000000/activate"),
        ("DELETE", "/tasks/00000000-0000-0000-0000-000000000000"),
    ],
)
def test_api_key_is_denied_outside_integration_routes(api_key_client, method, path):
    response = api_key_client.request(method, path, json={})
    assert response.status_code == 403


def test_revoked_api_key_cannot_create_campaign(requester_client, client):
    created = requester_client.post("/apikeys", json={"name": "temporary"}).json()
    assert requester_client.delete(f"/apikeys/{created['id']}").status_code == 200
    response = client.post(
        "/campaigns", json=campaign_payload(), headers={"X-API-Key": created["key"]}
    )
    assert response.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["lose_requester", "become_admin"])
async def test_existing_key_rejects_changed_owner_privileges(
    api_key_client, requester_user, db_session, change
):
    if change == "lose_requester":
        requester_user.roles = [Role.WORKER]
    else:
        requester_user.is_superuser = True
    db_session.add(requester_user)
    await db_session.commit()
    assert api_key_client.post("/campaigns", json=campaign_payload()).status_code == 403


@pytest.mark.asyncio
async def test_api_key_uploads_are_limited_to_task_resources(
    api_key_client, requester_user, db_session
):
    campaign = api_key_client.post("/campaigns", json=campaign_payload()).json()
    task = api_key_client.post(
        "/tasks", json=task_payload(campaign["id"], task_content_type="image")
    ).json()
    upload = api_key_client.post("/uploads", json={
        "client_upload_id": str(uuid4()), "purpose": "task_resource",
        "task_id": task["id"], "original_name": "image.png",
        "content_type": "image/png", "size_bytes": 4,
    })
    assert upload.status_code == 200
    assert api_key_client.get(f"/uploads/{upload.json()['id']}").status_code == 200
    response_upload = api_key_client.post("/uploads", json={
        "client_upload_id": str(uuid4()), "purpose": "assignment_response",
        "assignment_id": str(uuid4()), "original_name": "answer.png",
        "content_type": "image/png", "size_bytes": 4,
    })
    assert response_upload.status_code == 403

    existing = FileUploadSession(
        user_id=requester_user.id, client_upload_id=uuid4(), purpose="assignment_response",
        assignment_id=uuid4(), storage_path="answer.png", multipart_upload_id="upload",
        original_name="answer.png", content_type="image/png", size_bytes=4,
        part_size_bytes=5 * 1024 * 1024, status="completed",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db_session.add(existing)
    await db_session.commit()
    for method, suffix in (("GET", ""), ("POST", "/part-urls"), ("POST", "/complete"), ("DELETE", "")):
        response = api_key_client.request(method, f"/uploads/{existing.id}{suffix}", json={"part_numbers": [1]})
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_api_key_downloads_only_completed_owned_result_files(
    api_key_client, authenticated_client, client_factory, user, db_session
):
    campaign_id = api_key_client.post("/campaigns", json=campaign_payload()).json()["id"]
    task_id = api_key_client.post(
        "/tasks", json=task_payload(campaign_id, required_assignments=1)
    ).json()["id"]
    assignment = TaskAssignment(
        task_id=UUID(task_id), worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED, result_data_json={"answer": "file"},
    )
    db_session.add(assignment)
    await db_session.flush()
    file = AssignmentResponseFile(
        assignment_id=assignment.id, storage_path="result.png",
        question_key="answer", original_name="result.png", content_type="image/png", size_bytes=4,
    )
    db_session.add(file)
    await db_session.commit()
    path = f"/task_assignments/{assignment.id}/response-files/{file.id}"
    assert api_key_client.get(path, follow_redirects=False).status_code == 404
    user.roles = [Role.WORKER, Role.REQUESTER]
    db_session.add(user)
    await db_session.commit()
    other_key = authenticated_client.post("/apikeys", json={"name": "other"}).json()["key"]
    other_client = client_factory()
    other_client.headers.update({"X-API-Key": other_key})
    assignment.status = TaskAssignmentStatus.ACCEPTED
    db_session.add(assignment)
    await db_session.commit()
    task_export = api_key_client.get(f"/export/task/{task_id}").json()
    campaign_export = api_key_client.get(f"/export/campaign/{campaign_id}").json()
    assert task_export["files"][0]["url"] == f"/api{path}"
    assert campaign_export["results"][0]["files"][0]["url"] == f"/api{path}"
    assert api_key_client.get(path, follow_redirects=False).status_code == 307
    assert other_client.get(path, follow_redirects=False).status_code == 404


@pytest.mark.asyncio
async def test_admin_can_revoke_another_users_api_key(
    client,
    user,
    requester_user,
    db_session,
    fake_redis,
    monkeypatch,
):
    api_key = APIKey(
        name="requester key",
        hashed_key="requester-key-hash",
        key_hint="abcd1234",
        user_id=requester_user.id,
    )
    db_session.add(api_key)
    await db_session.commit()
    await fake_redis.set(f"apikey:{api_key.hashed_key}", "cached")

    async def override_current_user() -> CurrentUserContext:
        return CurrentUserContext(
            session_id="admin-session",
            user_id=user.id,
            username=user.username,
            is_superuser=True,
        )

    dependency = get_args(CurrentUser)[1].dependency
    monkeypatch.setitem(app.dependency_overrides, dependency, override_current_user)

    response = client.delete(f"/apikeys/{api_key.id}")

    assert response.status_code == 200
    assert response.json() == {"message": "api key revoked"}
    assert await db_session.get(APIKey, api_key.id) is None
    assert await fake_redis.get(f"apikey:{api_key.hashed_key}") is None
