"""Dependency container. Built once per Lambda worker; tests inject fakes with set_deps()."""
from dataclasses import dataclass
from typing import Any

from config import Settings, load_settings


@dataclass
class Deps:
    settings: Settings
    bedrock: Any
    memory: Any
    ddb: Any  # boto3 DynamoDB resource
    ses: Any  # boto3 sesv2 client
    secrets: Any = None  # boto3 secretsmanager client (chaos token only)


_deps: Deps | None = None


def build_deps(settings: Settings) -> Deps:
    import boto3
    from botocore.config import Config

    from clients.bedrock import Bedrock
    from clients.memory import MemoryClient

    return Deps(
        settings=settings,
        bedrock=Bedrock(
            boto3.client(
                "bedrock-runtime",
                region_name=settings.region,
                config=Config(read_timeout=20, retries={"max_attempts": 1, "mode": "standard"}),
            ),
            settings.model_id,
        ),
        memory=MemoryClient(
            boto3.client(
                "lambda",
                region_name=settings.region,
                config=Config(read_timeout=20, retries={"max_attempts": 1, "mode": "standard"}),
            ),
            settings.memory_function,
        ),
        ddb=boto3.resource("dynamodb", region_name=settings.region),
        ses=boto3.client("sesv2", region_name=settings.region),
        secrets=boto3.client("secretsmanager", region_name=settings.region),
    )


def get_deps() -> Deps:
    global _deps
    if _deps is None:
        _deps = build_deps(load_settings())
    return _deps


def set_deps(deps: Deps | None) -> None:
    global _deps
    _deps = deps
