from decimal import Decimal

import pytest

from src.app.modules.auth.models.Users import User
from src.app.modules.campaigns.models.Campaigns import AcceptanceStrategy, Campaign
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task


@pytest.mark.asyncio
async def test_assignment_reads_are_owner_scoped_and_omit_sensitive_fields(
    authenticated_client,
    db_session,
    requester_user: User,
    user: User,
):
    campaign = Campaign(
        requester_id=requester_user.id,
        title="Private campaign",
        description="",
        acceptance_strategy=AcceptanceStrategy.AUTO_ACCEPT,
    )
    db_session.add(campaign)
    await db_session.commit()
    await db_session.refresh(campaign)

    task = Task(
        campaign_id=campaign.id,
        data_json={"instruction": "Private task"},
        reward=Decimal("1.00"),
        owner_id=requester_user.id,
    )
    db_session.add(task)
    await db_session.commit()
    await db_session.refresh(task)

    assignment = TaskAssignment(
        task_id=task.id,
        worker_id=user.id,
        status=TaskAssignmentStatus.SUBMITTED,
        result_data_json={"answer": "private result"},
        token="private-token",
    )
    db_session.add(assignment)
    await db_session.commit()
    await db_session.refresh(assignment)

    own_response = authenticated_client.get(f"/task_assignments/{assignment.id}")
    other_user_response = authenticated_client.get(
        f"/task_assignments/users/{requester_user.id}"
    )

    assert own_response.status_code == 200
    assert "token" not in own_response.json()
    assert "result_data_json" not in own_response.json()
    assert other_user_response.status_code == 403
