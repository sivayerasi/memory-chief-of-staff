"""Calls the single-copy memory Lambda; retries throttling with backoff + jitter (ADR-001)."""
import json
import random
import time

from errors import MemoryBusy, MemoryFailed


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
