import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from sqlmodel import select

from scripts.seed_demo_data import seed_demo_data
from src.app.modules.audit.models.Dispute import Dispute
from src.app.modules.auth.models.Users import Role, User
from src.app.modules.campaigns.models.Campaigns import Campaign, CampaignStatus
from src.app.modules.finance.models.Transaction import Transaction
from src.app.modules.finance.models.Wallet import Wallet
from src.app.modules.notifications.models.Notifications import Notification
from src.app.modules.tasks.models.TaskAssignments import (
    TaskAssignment,
    TaskAssignmentStatus,
)
from src.app.modules.tasks.models.Tasks import Task, TaskAnswerType


def test_demo_seed_imports_user_relationship_models_in_standalone_process():
    project_dir = Path(__file__).resolve().parents[2]
    code = (
        "from scripts import seed_demo_data; "
        "from src.app.modules.auth.models.Users import User; "
        "User(username='demo_test', email='demo_test@example.com', "
        "hashed_password='hash', email_blind_index='index')"
    )
    subprocess.run(
        [sys.executable, "-c", code],
        cwd=project_dir,
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.mark.asyncio
async def test_demo_seed_is_repeatable_without_resetting_wallets(db_session):
    await seed_demo_data(db_session, "TestDemoPassword123!")
    await db_session.commit()

    requester_result = await db_session.exec(
        select(User).where(User.username == "annotio_demo_requester")
    )
    requester = requester_result.one()
    wallet = await db_session.get(Wallet, requester.id)
    assert wallet is not None
    assert wallet.available_balance == Decimal("100.00")
    assert wallet.locked_balance == Decimal("6.50")
    wallet.available_balance += Decimal("7.00")
    await db_session.commit()

    await seed_demo_data(db_session, "DifferentPassword123!")
    await db_session.commit()

    assert wallet.available_balance == Decimal("107.00")
    assert wallet.locked_balance == Decimal("6.50")
    assert len((await db_session.exec(select(User))).all()) == 2
    auditor_result = await db_session.exec(
        select(User).where(User.username == "annotio_demo_auditor")
    )
    auditor = auditor_result.one()
    assert Role.AUDITOR in auditor.roles
    auditor_wallet = await db_session.get(Wallet, auditor.id)
    assert auditor_wallet is not None
    assert auditor_wallet.available_balance == Decimal("21.00")

    campaigns = (await db_session.exec(select(Campaign))).all()
    assert len(campaigns) == 2
    assert {campaign.status for campaign in campaigns} == {
        CampaignStatus.ACTIVE,
        CampaignStatus.DRAFT,
    }
    tasks = (await db_session.exec(select(Task))).all()
    assert len(tasks) == 9
    assert {task.task_answer_type for task in tasks} == {
        TaskAnswerType.TEXT,
        TaskAnswerType.SINGLE_CHOICE,
        TaskAnswerType.MULTIPLE_CHOICE,
    }
    assignments = (await db_session.exec(select(TaskAssignment))).all()
    assert len(assignments) == 7
    assert {assignment.status for assignment in assignments} >= {
        TaskAssignmentStatus.SUBMITTED,
        TaskAssignmentStatus.DISPUTED,
        TaskAssignmentStatus.EXPIRED,
        TaskAssignmentStatus.REJECTED_PENDING,
        TaskAssignmentStatus.REJECTED,
        TaskAssignmentStatus.RESERVED,
        TaskAssignmentStatus.ACCEPTED,
    }
    assert len((await db_session.exec(select(Dispute))).all()) == 2
    assert len((await db_session.exec(select(Notification))).all()) == 4
    assert len((await db_session.exec(select(Transaction))).all()) == 5
