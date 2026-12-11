"""The credentials of the tests and the values of the fake credential store. The system names are invented.

The user name and the password are the login of the verified fake of the Agent Broker.
"""
from maya_auth import FakeSecret

from gustaw_voice_code_voice_client.credentials import Credentials, SecretRef

VAULT = "vault-example"
CREDENTIALS = Credentials(vault=VAULT, socket="", secrets={
    "broker_username": SecretRef(system="Example Broker 01", key="username", env="GUSTAW_VOICE_CODE_BROKER_USERNAME"),
    "broker_password": SecretRef(system="Example Broker 01", key="password", env="GUSTAW_VOICE_CODE_BROKER_PASSWORD"),
    "hf_token": SecretRef(system="Example HF 01", key="token", env="GUSTAW_VOICE_CODE_HF_TOKEN"),
    "discord_bot_token": SecretRef(system="Example Discord 01", key="token", env="GUSTAW_VOICE_CODE_DISCORD_BOT_TOKEN"),
})
SECRET_VALUES = {"broker_username": "broker-user", "broker_password": "broker-test-password",
                 "hf_token": "hf-test-token", "discord_bot_token": "discord-test-token"}
FAKE_SECRETS = [FakeSecret(vault=VAULT, system=ref.system, key=ref.key, value=SECRET_VALUES[name])
                for name, ref in CREDENTIALS.secrets.items()]
