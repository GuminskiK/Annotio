import base64
import os
import secrets

os.environ.setdefault(
    "ASSIGNMENT_ENCRYPTION_KEY",
    base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
)
os.environ.setdefault(
    "TOTP_ENCRYPTION_KEY",
    base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
)

pytest_plugins = (
    "tests.conf_and_utils.sql_lite",
    "tests.conf_and_utils.FakeServices",
    "tests.conf_and_utils.fixtures",
    "tests.conf_and_utils.user_fixtures",
)
