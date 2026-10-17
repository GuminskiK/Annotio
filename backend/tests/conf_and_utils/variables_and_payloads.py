TEST_USER_USERNAME = "TestUser"
TEST_USER_EMAIL = "TestUser@example.com"
TEST_USER_PASSWORD = "TestPassword123!"

TEST_REQUESTER_USERNAME = "TestRequester"
TEST_REQUESTER_EMAIL = "TestRequester@example.com"
TEST_REQUESTER_PASSWORD = "TestPassword123!"

def campaign_payload(title: str = "Test campaign") -> dict:
    return {
        "title": title,
        "description": "Campaign used by integration tests",
        "acceptance_strategy": "auto_accept",
    }


def task_payload(campaign_id: str, reward: str = "2.50", time_limit_minutes: int = 30,
                required_assignments: int = 2, task_content_type: str = "text",
                task_answer_type: str = "text") -> dict:
    return {
        "campaign_id": campaign_id,
        "data_json": {"instruction": "Test task"},
        "reward": reward,
        "required_assignments": required_assignments,
        "time_limit_minutes": time_limit_minutes,
        "task_content_type": task_content_type,
        "task_answer_type": task_answer_type,
    }