"""Thin wrapper over Bedrock converse() (IAM role auth, no API key)."""
from botocore.exceptions import ClientError
from errors import BedrockThrottled

_RETRYABLE_CODES = {"ThrottlingException", "ServiceUnavailableException", "ModelNotReadyException"}


class Bedrock:
    def __init__(self, client, model_id: str) -> None:
        self.client = client
        self.model_id = model_id

    def _converse(self, **kwargs) -> dict:
        try:
            return self.client.converse(modelId=self.model_id, **kwargs)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in _RETRYABLE_CODES:
                raise BedrockThrottled(str(exc)) from exc
            raise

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
