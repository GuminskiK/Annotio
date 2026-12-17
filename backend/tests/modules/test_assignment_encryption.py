import base64
import secrets

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr, ValidationError
from sqlalchemy import text

from src.app.core.config import Settings, settings
from src.app.modules.auth.utils.email_crypto import decrypt_email
from src.app.modules.campaigns.models.Campaigns import Campaign
from src.app.modules.tasks.models.TaskAssignments import TaskAssignment
from src.app.modules.tasks.models.Tasks import Task


def test_decrypts_email_encrypted_with_gcm_envelope():
    key = base64.b64decode(settings.EMAIL_ENCRYPTION_KEY)
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(key).encrypt(
        nonce, b"person@example.com", b"annotio:user-email:v1"
    )
    ciphertext = "gcm:v1:" + base64.urlsafe_b64encode(nonce + encrypted).decode()
    assert decrypt_email(ciphertext) == "person@example.com"


def test_assignment_key_is_required_valid_and_distinct(monkeypatch):
    monkeypatch.delenv("ASSIGNMENT_ENCRYPTION_KEY", raising=False)
    with pytest.raises(ValidationError, match="ASSIGNMENT_ENCRYPTION_KEY"):
        Settings(_env_file=None)
    with pytest.raises(ValidationError, match="ASSIGNMENT_ENCRYPTION_KEY"):
        Settings(_env_file=None, ASSIGNMENT_ENCRYPTION_KEY="invalid")
    email_key = base64.b64encode(secrets.token_bytes(32)).decode()
    with pytest.raises(ValidationError, match="must differ"):
        Settings(
            _env_file=None,
            ASSIGNMENT_ENCRYPTION_KEY=email_key,
            EMAIL_ENCRYPTION_KEY=email_key,
        )


@pytest.mark.asyncio
async def test_assignment_fields_are_encrypted_at_rest_and_round_trip(
    db_session, requester_user, user
):
    campaign = Campaign(
        requester_id=requester_user.id, title="Encryption", description=""
    )
    db_session.add(campaign)
    await db_session.flush()
    task = Task(campaign_id=campaign.id, owner_id=requester_user.id)
    db_session.add(task)
    await db_session.flush()
    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        result_data_json={"answer": "secret result"},
        draft_data_json={"answers": {"q": "secret draft"}},
    )
    db_session.add(assignment)
    await db_session.commit()
    await db_session.refresh(assignment)
    result = await db_session.execute(
        text(
            "SELECT result_data_json, draft_data_json FROM taskassignment "
            "WHERE id = :id"
        ),
        {"id": assignment.id.hex},
    )
    result_ciphertext, draft_ciphertext = result.one()
    assert result_ciphertext.startswith("gcm:v1:")
    assert draft_ciphertext.startswith("gcm:v1:")
    assert "secret" not in result_ciphertext
    assert "secret" not in draft_ciphertext
    assert assignment.result_data_json == {"answer": "secret result"}
    assert assignment.draft_data_json == {"answers": {"q": "secret draft"}}


def test_ciphertext_rejects_wrong_keys_and_field_swaps(monkeypatch):
    from sqlalchemy.dialects.sqlite import dialect

    from src.app.modules.tasks.models.encrypted_json import EncryptedAssignmentJSON

    result = EncryptedAssignmentJSON("result")
    draft = EncryptedAssignmentJSON("draft")
    cipher = result.process_bind_param({"answer": "private"}, dialect())
    assert cipher is not None
    assert cipher != result.process_bind_param({"answer": "private"}, dialect())
    with pytest.raises(ValueError, match="Ciphertext is invalid"):
        draft.process_result_value(cipher, dialect())

    other_key = base64.b64encode(secrets.token_bytes(32)).decode()
    monkeypatch.setattr(settings, "ASSIGNMENT_ENCRYPTION_KEY", SecretStr(other_key))
    with pytest.raises(ValueError, match="Ciphertext is invalid"):
        result.process_result_value(cipher, dialect())
