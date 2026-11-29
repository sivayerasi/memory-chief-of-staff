"""Thin wrapper over Bedrock converse() (IAM role auth, no API key).

Throttling: the account allows only 10 Claude requests/minute, so a throttled call is
retried with growing waits, but only while there is time left before the request
deadline (the API must answer within 30 s). Out of time -> BedrockThrottled.
"""
import random
import time

from botocore.exceptions import ClientError
from errors import BedrockThrottled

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
