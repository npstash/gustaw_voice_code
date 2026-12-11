"""The credentials of the tests and the values of the fake credential store. The system names are invented.

The user name and the password are the login of the verified fake of the Agent Broker.
"""
from gustaw_agent_broker_client.testing import PASSWORD, USERNAME
from maya_auth import FakeSecret

from gustaw_voice_code_voice_client.credentials import Credentials, SecretRef

VAULT = "vault-example"
CREDENTIALS = Credentials(
    vault=VAULT, socket="",
    broker_username=SecretRef(system="Example Broker 01", key="username", env="GUSTAW_VOICE_CODE_BROKER_USERNAME"),
    broker_password=SecretRef(system="Example Broker 01", key="password", env="GUSTAW_VOICE_CODE_BROKER_PASSWORD"),
    hf_token=SecretRef(system="Example HF 01", key="token", env="GUSTAW_VOICE_CODE_HF_TOKEN"))
DISCORD_BOT_TOKEN = SecretRef(system="Example Discord 01", key="token", env="GUSTAW_VOICE_CODE_DISCORD_BOT_TOKEN")
# Each secret of the tests with its value in the fake store.
SECRET_VALUES: list[tuple[SecretRef, str]] = [
    (CREDENTIALS.broker_username, USERNAME), (CREDENTIALS.broker_password, PASSWORD),
    (CREDENTIALS.hf_token, "hf-test-token"), (DISCORD_BOT_TOKEN, "discord-test-token")]
FAKE_SECRETS = [FakeSecret(vault=VAULT, system=ref.system, key=ref.key, value=value) for ref, value in SECRET_VALUES]
