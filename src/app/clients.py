"""Everything that talks to the outside: Claude (Bedrock), the memory Lambda, and the Deps container.

Deps is built once per Lambda worker; tests inject fakes with set_deps()."""
import json
import random
import time
from dataclasses import dataclass
from typing import Any

from botocore.exceptions import ClientError
from common import BedrockThrottled, MemoryBusy, MemoryFailed
from config import Settings, load_settings

# ---------------- Claude on Bedrock ----------------
# Thin wrapper over converse() (IAM role auth, no API key). The account allows 10 Claude requests/minute,
# so a throttled call is retried with growing waits, but only while time is left before the request deadline.
_RETRYABLE_CODES = {"ThrottlingException", "ServiceUnavailableException", "ModelNotReadyException"}
DEFAULT_BUDGET_SECONDS = 10.0  # when no request deadline is set
MIN_CALL_SECONDS = 4.0         # time a Claude call needs; don't start a retry with less left
FIRST_WAIT, MAX_WAIT = 1.5, 6.0


class Bedrock:
    def __init__(self, client, model_id: str, sleep=time.sleep, clock=time.monotonic) -> None:
        self.client = client
        self.model_id = model_id
        self._sleep = sleep
        self._clock = clock
        self._deadline = None

    def set_deadline(self, seconds_left: float | None) -> None:
        self._deadline = None if seconds_left is None else self._clock() + max(0.0, seconds_left)

    def _converse(self, **kwargs) -> dict:
        deadline = self._deadline or (self._clock() + DEFAULT_BUDGET_SECONDS)
        wait = FIRST_WAIT
        while True:
            try:
                return self.client.converse(modelId=self.model_id, **kwargs)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") not in _RETRYABLE_CODES:
                    raise
                pause = wait * random.uniform(0.7, 1.3)
                if deadline - self._clock() - pause < MIN_CALL_SECONDS:
                    raise BedrockThrottled(str(exc)) from exc
                self._sleep(pause)
                wait = min(wait * 2, MAX_WAIT)

    def text(self, system: str, messages: list, max_tokens: int = 800) -> str:
        resp = self._converse(
            system=[{"text": system}],
            messages=messages,
            inferenceConfig={"maxTokens": max_tokens, "temperature": 0},
        )
        blocks = resp["output"]["message"]["content"]
        return "".join(b.get("text", "") for b in blocks).strip()

    def converse_tools(self, system: str, messages: list, tool_specs: dict, max_tokens: int = 800) -> dict:
        """One agent turn with tools available. Returns {"stop_reason", "message"}."""
        resp = self._converse(
            system=[{"text": system}],
            messages=messages,
            inferenceConfig={"maxTokens": max_tokens, "temperature": 0},
            toolConfig={"tools": [
                {"toolSpec": {"name": n, "description": s["description"], "inputSchema": {"json": s["schema"]}}}
                for n, s in tool_specs.items()
            ]},
        )
        return {"stop_reason": resp.get("stopReason"), "message": resp["output"]["message"]}

    def forced_tool(self, system: str, user_text: str, name: str, description: str, schema: dict,
                    max_tokens: int = 400) -> dict:
        """Force Claude to answer by calling one tool; return that tool's input."""
        resp = self._converse(
            system=[{"text": system}],
            messages=[{"role": "user", "content": [{"text": user_text}]}],
            inferenceConfig={"maxTokens": max_tokens, "temperature": 0},
            toolConfig={
                "tools": [{"toolSpec": {"name": name, "description": description,
                                        "inputSchema": {"json": schema}}}],
                "toolChoice": {"tool": {"name": name}},
            },
        )
        for block in resp["output"]["message"]["content"]:
            tool_use = block.get("toolUse")
            if tool_use and tool_use.get("name") == name:
                return tool_use.get("input") or {}
        raise ValueError(f"model did not call {name}")


# ---------------- memory Lambda (ChromaDB) ----------------
# Retries throttling with backoff + jitter (ADR-001).
class MemoryClient:
    def __init__(self, lambda_client, function_name: str, max_attempts: int = 6) -> None:
        self.client = lambda_client
        self.function_name = function_name
        self.max_attempts = max_attempts

    def call(self, payload: dict) -> dict:
        for attempt in range(self.max_attempts):
            try:
                resp = self.client.invoke(
                    FunctionName=self.function_name, Payload=json.dumps(payload).encode()
                )
            except self.client.exceptions.TooManyRequestsException:
                time.sleep(min(2.0, 0.1 * 2**attempt) * random.uniform(0.5, 1.5))
                continue
            body = json.loads(resp["Payload"].read() or b"{}")
            if resp.get("FunctionError") or not body.get("ok", False):
                raise MemoryFailed(str(body.get("error") or body.get("errorMessage") or body)[:300])
            return body.get("result", {})
        raise MemoryBusy(f"memory still busy after {self.max_attempts} attempts")


# ---------------- dependency container ----------------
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


    return Deps(
        settings=settings,
        bedrock=Bedrock(
            boto3.client(
                "bedrock-runtime",
                region_name=settings.region,
                config=Config(read_timeout=12, retries={"max_attempts": 1, "mode": "standard"}),
            ),
            settings.model_id,
        ),
        memory=MemoryClient(
            boto3.client(
                "lambda",
                region_name=settings.region,
                config=Config(read_timeout=15, retries={"max_attempts": 1, "mode": "standard"}),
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
