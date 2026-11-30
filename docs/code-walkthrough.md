# Code walkthrough: every module, every line, in plain words

For the code review. Read the modules in this order: it is the order a request travels.

| # | File | One-line job |
|---|---|---|
| 1 | `src/app/handler.py` | The front door AWS calls |
| 2 | `src/app/workflow.py` | The recipe: which step runs when |
| 3 | `src/app/common.py` | Small shared helpers (errors, time, metrics) |
| 4 | `src/app/config.py` | Settings from environment variables |
| 5 | `src/app/clients.py` | Talks to Claude and to the memory Lambda; the "toolbox" |
| 6 | `src/app/guardrails.py` | Input check, answer guard, escalation |
| 7 | `src/app/agent.py` | Route, fetch memory, one Claude turn |
| 8 | `src/app/tools.py` | The 7 tools Claude may call |
| 9 | `src/app/store.py` | Reads and writes the four memories |
| 10 | `src/app/reconcile.py` | "Fresher fact wins" |
| 11 | `src/app/audit.py` | The audit log |
| 12 | `src/app/faults.py` | Chaos-test switches |
| 13 | `src/app/followups.py` | The hourly follow-up job and its cap |
| 14 | `src/memory/handler.py`, `embedding.py` | The ChromaDB memory Lambda |

## Ten words you need

- **dictionary** `{"a": 1}`: labelled boxes. `d["a"]` opens a box. `d.get("a", 0)` opens it and gives `0` if it is missing.
- **list** `[1, 2]`: an ordered row of items.
- **function** `def name(inputs):`: a named block of steps. `return` hands back the result.
- **import** `from x import y`: use `y` from file `x.py`.
- **try / except**: try something; if it fails, run a backup plan instead of crashing.
- **raise**: stop on purpose and signal an error.
- **class / object**: a blueprint and the thing made from it. `deps.bedrock.forced_tool(...)` means "ask the Claude client to do forced_tool".
- **state**: one dictionary per request. Every step adds something to it.
- **deps**: the toolbox object: Claude client, memory client, database, email.
- **f-string** `f"Hi {name}"`: text with holes filled by real values.

---

# 1. `handler.py`: the front door

AWS calls one function, `handler`, for every event. This file works out what kind of event it is.

```python
import base64
import json
```
- `json` converts between text and dictionaries. `base64` decodes text that arrives in an encoded form.

```python
import workflow
from clients import get_deps
from common import InvalidInput
from guardrails import validate_user_id
from store import list_open_tasks
```
- Bring in code from our other files: the recipe (`workflow`), the toolbox getter, the "bad input" error, the user-id checker, and the task-list reader.

```python
SWEEP_INPUT_KEYS = ("user_ids", "faults", "chaos_token")
```
- The only fields the hourly job accepts. Anything else is ignored.

```python
def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body, default=str),
    }
```
- Builds the answer API Gateway expects: a status number (200 OK, 400 bad input, 404 not found), headers, and the body as text.
- `json.dumps` turns a dictionary into JSON text. `default=str` writes anything odd (like a date) as text instead of crashing.
- `no-store` stops the browser from reusing an old reply.

```python
def _json_body(event: dict) -> dict:
    raw = event.get("body") or ""
```
- Take the request body; if there isn't one, use empty text.

```python
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
```
- Sometimes the body arrives encoded. Decode it back to normal text.

```python
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise InvalidInput("body must be JSON") from exc
```
- Turn the text into a dictionary. If it is not valid JSON, stop with our own clear error.

```python
    if not isinstance(body, dict):
        raise InvalidInput("body must be a JSON object")
    return body
```
- Valid JSON could still be just `5`. We need a dictionary, so reject anything else.

```python
def _chat(event: dict, deps) -> dict:
    try:
        payload = _json_body(event)
    except InvalidInput as exc:
        return _response(400, {"reply": workflow.INVALID_REPLY, "invalid": True, "detail": str(exc)})
    out = workflow.run_chat(payload, deps)
    return _response(400 if out.get("invalid") else 200, out)
```
- Read the body; if bad, answer 400 right away.
- Otherwise run the whole chat recipe (`workflow.run_chat`) and return its result, with 400 if the recipe said "invalid" and 200 if not.

```python
def _http(event: dict, deps) -> dict:
    http = event.get("requestContext", {}).get("http", {})
    method, path = http.get("method"), event.get("rawPath")
```
- Pull the HTTP method (GET or POST) and the path out of the event.

```python
    if method == "POST" and path == "/api/chat":
        return _chat(event, deps)
```
- A POST to `/api/chat` is a chat message.

```python
    if method == "GET" and path == "/api/tasks":
        try:
            user_id = validate_user_id((event.get("queryStringParameters") or {}).get("user_id"))
        except InvalidInput as exc:
            return _response(400, {"error": str(exc)})
        return _response(200, {"user_id": user_id, "tasks": list_open_tasks(user_id, deps)})
```
- A GET to `/api/tasks?user_id=...` feeds the tasks panel.
- The user id (the part after `?`) is checked first. Outside data is never trusted unchecked.
- On success, return the user's open tasks.

```python
    return _response(404, {"error": "not found"})
```
- Any other path: 404.

```python
def handler(event, _context):
    deps = get_deps()
```
- The function AWS calls. `get_deps()` returns the toolbox (built once, then reused). `_context` is unused.

```python
    if isinstance(event, dict) and "http" in (event.get("requestContext") or {}):
        return _http(event, deps)
```
- If the event is a dictionary that carries web-request info, treat it as a web request.

```python
    if isinstance(event, dict) and event.get("workflow") == "sweep":
        return workflow.run_sweep({k: event[k] for k in SWEEP_INPUT_KEYS if k in event}, deps)
```
- If the event says `{"workflow": "sweep"}`, it is the hourly timer. Copy over only the allowed keys, then run the sweep recipe.

```python
    raise InvalidInput("unknown event")
```
- Anything else is a mistake; reject it.

---

# 2. `workflow.py`: the recipe

Two recipes, `run_chat` and `run_sweep`. Each step is a function that takes `(state, deps)` and returns the updated state.

```python
import copy
import json
import time
```
- `copy` makes a full duplicate (used for the retry). `json` writes error details. `time` is used to wait.

```python
from agent import agent_turn, fetch_memory, route
from audit import DEGRADED_REPLY, audit, audit_failure
from common import InvalidInput, MemoryBusy, seconds_left
from followups import (audit_sweep, audit_sweep_failure, claim_task, group_by_user, list_due_tasks, send_digest)
from guardrails import escalate, guard, validate
```
- This file imports every step. It is the one place that knows them all.

```python
AGENT_TURN_MIN_SECONDS = 8.0
MEMORY_RETRY_PAUSE = 1.0
INVALID_REPLY = "Invalid input. Please send a user id and a message."
```
- Do not start another Claude turn with under 8 seconds left (one call can take about 12 s and the Lambda dies at 29 s).
- If memory is busy, wait 1 second before retrying.
- The message shown for bad input.

```python
def reply(state: dict, deps) -> dict:
    route_info = state.get("route") or {}
    memory = state.get("memory") or {}
```
- `reply` builds the final JSON for the page. First, fetch the `route` and `memory` parts of the state, or empty dictionaries if they are missing.

```python
    return {
        "request_id": state["request_id"],
        "reply": state.get("answer", ""),
        "memory_used": route_info.get("memory", []),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "route_reason": route_info.get("reason", ""),
        "tools_called": [t["tool"] for t in state.get("tools_called", [])],
        "turns": int(state.get("turns", 0)),
        "escalated": bool(state.get("escalated", False)),
    }
```
- Only the fields the page needs: the request id, the answer text, which memories were used, the hit/miss status of each (`{"long_term": "hit"}`), the reason for routing, the names of the tools called, how many turns, and whether it escalated. These are the tags under each reply on the website.

```python
ACTIONS = {
    "validate": validate, "route": route, "fetch_memory": fetch_memory, "agent_turn": agent_turn,
    "escalate": escalate, "guard": guard, "audit": audit, "reply": reply, "audit_failure": audit_failure,
    "list_due_tasks": list_due_tasks, "claim_task": claim_task, "group_by_user": group_by_user,
    "send_digest": send_digest, "audit_sweep": audit_sweep, "audit_sweep_failure": audit_sweep_failure,
}
```
- A lookup table: step name to function. It lets one helper (`_run_step`) run and retry any step by name, and lets tests replace one step. It has nothing to do with the AWS service called Step Functions.

```python
def _error(exc: Exception) -> dict:
    return {"Error": type(exc).__name__, "Cause": json.dumps({"errorMessage": str(exc)})}
```
- Turns a caught error into a small dictionary: the error's name and its message. The failure log uses it.

```python
def _time_left(state: dict) -> float:
    left = seconds_left(state)
    return float("inf") if left is None else left
```
- Seconds remaining for this request. If no deadline is set yet, say "infinite" (no limit).

```python
def _run_step(name: str, state: dict, deps) -> dict:
    if hasattr(deps.bedrock, "set_deadline"):
        deps.bedrock.set_deadline(seconds_left(state))
```
- Before each step, tell the Claude client how much time is left, so it stops retrying when time is up.

```python
    snapshot = copy.deepcopy(state)
    try:
        return ACTIONS[name](state, deps)
    except MemoryBusy:
        time.sleep(MEMORY_RETRY_PAUSE)
        return ACTIONS[name](snapshot, deps)
```
- Save a clean copy of the state, then run the step by name.
- If memory is overloaded (`MemoryBusy`), wait 1 second and run the step once more from the clean copy. Any other error passes up to `run_chat`.

```python
def _chat_failed(state: dict, exc: Exception, deps) -> dict:
    try:
        return ACTIONS["audit_failure"]({**state, "error": _error(exc)}, deps)
    except Exception:
        return {"reply": DEGRADED_REPLY, "degraded": True, "error": type(exc).__name__}
```
- The safety net. Log the failure and return the honest "Sorry, I couldn't complete that" reply.
- If even logging fails, return a fixed reply. The user always gets an answer.

```python
def run_chat(payload: dict, deps) -> dict:
    try:
        state = ACTIONS["validate"](dict(payload), deps)
    except InvalidInput as exc:
        return {"reply": INVALID_REPLY, "invalid": True, "detail": str(exc)}
    except Exception as exc:
        return _chat_failed({}, exc, deps)
```
- Step 1: validate the input and build the first state. Bad input returns "Invalid input" immediately, with no Claude call. Any other error goes to the safety net.

```python
    try:
        state = _run_step("route", state, deps)
        state = _run_step("fetch_memory", state, deps)
```
- Step 2: decide which memory is needed. Step 3: fetch it.

```python
        while True:
            if _time_left(state) < AGENT_TURN_MIN_SECONDS:
                state["out_of_time"] = True
                state = _run_step("escalate", state, deps)
                break
```
- The agent loop starts. First check: less than 8 seconds left? Mark out of time, escalate ("I ran out of time..."), and leave the loop.

```python
            state = _run_step("agent_turn", state, deps)
            if state.get("done"):
                break
```
- Run one Claude turn. If Claude has finished, leave the loop.

```python
            if int(state.get("turns", 0)) >= int(state.get("max_turns", deps.settings.max_turns)):
                state = _run_step("escalate", state, deps)
                break
```
- If the turn count reached the cap (5, or lower if the request asked), escalate and leave. This is the "planning-turn cap".

```python
        state = _run_step("guard", state, deps)
        state = _run_step("audit", state, deps)
        return _run_step("reply", state, deps)
```
- After the loop: check the answer is not invented, write the audit record, and return the final reply.

```python
    except Exception as exc:
        return _chat_failed(state, exc, deps)
```
- If anything above crashes, use the safety net.

```python
def run_sweep(payload: dict, deps) -> dict:
    state = dict(payload)
    try:
        state = ACTIONS["list_due_tasks"](state, deps)
        state["claims"] = []
        for task in state["tasks"]:
            state["claims"].append(ACTIONS["claim_task"](task, deps))
```
- The hourly recipe. Find tasks that are due. Then, for each task, try to "claim" it (this is where the frequency cap is enforced) and keep every result in a list.

```python
        state = ACTIONS["group_by_user"](state, deps)
        state["sent"] = []
        for digest in state["digests"]:
            state["sent"].append(ACTIONS["send_digest"](digest, deps))
        return ACTIONS["audit_sweep"](state, deps)
```
- Group the claimed tasks by user, send one email per user, and write a summary to the audit log.

```python
    except Exception as exc:
        try:
            summary = ACTIONS["audit_sweep_failure"]({**state, "error": _error(exc)}, deps)
            return {**summary, "logged": True}
        except Exception:
            return {"failed": True, "logged": False, "error": type(exc).__name__}
```
- If anything fails, record a `sweep_failed` entry. If even that fails, return a plain failure note. The job never crashes.

**Remember:**
```
chat:  validate → route → fetch_memory → [agent_turn ⟲] → guard → audit → reply
       stops when Claude is done, or 5 turns, or under 8 s left
sweep: list due → claim each → group by user → send each → audit
```

---

# 3. `common.py`: small shared helpers

Used by almost every other file. Three groups: error types, time and text helpers, and metrics.

```python
import json, re, time
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from pathlib import Path
```
- Python's built-in tools: JSON, pattern matching (`re`), clocks, exact decimals, a "remember the result" helper (`cache`), and file paths.

## Errors

```python
class InvalidInput(Exception):
    """Bad request data. Not retried; caught as InvalidInput."""
```
- A class is a blueprint. `class X(Exception)` makes a new kind of error called `X`. The text in triple quotes is only a description.
- Having named errors lets the code say "catch only this kind of failure".

The five error types and when they appear:
| Error | Meaning |
|---|---|
| `InvalidInput` | The user sent bad data (missing message, bad user id). |
| `BedrockThrottled` | Claude is too busy, even after retries. |
| `MemoryBusy` | The memory Lambda is overloaded. The workflow retries once. |
| `MemoryFailed` | The memory Lambda returned an error. |
| `InjectedFault` | A failure created on purpose by a chaos test. |

## Helpers

```python
PROMPTS = Path(__file__).parent / "prompts"
```
- The folder `prompts/` next to this file. `__file__` is this file's own path.

```python
def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")
```
- The current time as text, for example `2026-12-01T10:15:30.123+00:00`. It is in UTC (a world standard time zone). The `-> str` only says "this returns text".

```python
def now_epoch() -> int:
    return int(datetime.now(UTC).timestamp())
```
- The current time as a single number (seconds since 1970). Used for the 7-day expiry of chat history.

```python
@cache
def load_prompt(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")
```
- Read a prompt file such as `route.md` and return its text. `@cache` means "remember the result", so each file is read from disk once only.

```python
def plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    return value
```
- DynamoDB returns numbers in a special type (`Decimal`) that JSON can't write. This function converts them to normal numbers.
- If the value is a whole number, make it an `int`; otherwise a `float`.
- If it is a dictionary or a list, it calls itself on every item inside.

```python
def slug(value: str, limit: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")[:limit]
```
- Turns text into a safe key: lower-case it, replace every run of other characters with `_`, trim underscores at the ends, and cut it to 40 characters. `"Email Ravi!"` becomes `"email_ravi"`.

```python
def seconds_left(state: dict) -> float | None:
    deadline = state.get("deadline_ms")
    return None if not deadline else deadline / 1000 - time.time()
```
- Seconds remaining. The deadline is stored in milliseconds, so divide by 1000 and subtract the current time. If there is no deadline, return `None`.

## Metrics

```python
NAMESPACE = "SivaCos/ChiefOfStaff"
SERVICE = "chief-of-staff"

def emit(name: str, value: float = 1, unit: str = "Count") -> None:
    print(json.dumps({ "_aws": {...}, "Service": SERVICE, name: value }))
```
- `emit("MemoryMiss")` prints one line of JSON in a special format. CloudWatch reads those log lines and turns them into graph data, so we need no extra API call. This feeds the dashboard and the alarms.
- `value=1, unit="Count"` are defaults: if you don't pass them, it counts 1.

---

# 4. `config.py`: settings

```python
@dataclass(frozen=True)
class Settings:
    region: str
    model_id: str
    tasks_table: str
    ...
    max_turns: int = 5
    recall_max: int = 5
    followup_window_seconds: int = 86400
    followup_max_total: int = 3
    max_message_chars: int = 2000
    test_mode: bool = False
    chaos_secret_arn: str | None = None
```
- A `dataclass` is a short way to make a class that only holds values. `frozen=True` means the values can't be changed after they are created.
- Each line is a setting with its type. Those with `= 5` have a default.
- The important defaults: 5 planning turns, 5 facts per recall, a 24-hour follow-up window (86400 seconds), at most 3 follow-ups in total, and messages up to 2000 characters.

```python
def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    return Settings(
        region=env.get("AWS_REGION", "us-east-1"),
        model_id=env["MODEL_ID"],
        ...
        max_turns=int(env.get("MAX_TURNS", "5")),
        ...
        test_mode=env.get("TEST_MODE", "false").lower() == "true",
        chaos_secret_arn=env.get("CHAOS_SECRET_ARN") or None,
    )
```
- Reads the settings from **environment variables** (named values that the CDK code gives to the Lambda).
- `env["MODEL_ID"]` is required: it crashes if missing. `env.get("MAX_TURNS", "5")` is optional with a default.
- `int(...)` converts text to a number, because environment variables are always text.

---

# 5. `clients.py`: Claude, memory and the toolbox

Three classes live here: `Bedrock` (talks to Claude), `MemoryClient` (talks to the memory Lambda), and `Deps` (the toolbox that holds them).

## `Bedrock`: talks to Claude

```python
_RETRYABLE_CODES = {"ThrottlingException", "ServiceUnavailableException", "ModelNotReadyException"}
DEFAULT_BUDGET_SECONDS = 10.0
MIN_CALL_SECONDS = 4.0
FIRST_WAIT, MAX_WAIT = 1.5, 6.0
```
- These error codes mean "try again later". The other numbers control retrying: wait 1.5 seconds first, growing up to 6, and never start a retry unless 4 seconds remain.

```python
class Bedrock:
    def __init__(self, client, model_id, sleep=time.sleep, clock=time.monotonic):
        self.client = client
        self.model_id = model_id
        self._sleep = sleep
        self._clock = clock
        self._deadline = None
```
- `__init__` runs once when the object is created. `self` means "this object".
- It remembers the AWS connection, the model name, how to wait and how to read the clock. Tests can replace the last two to avoid real waiting.

```python
    def set_deadline(self, seconds_left):
        self._deadline = None if seconds_left is None else self._clock() + max(0.0, seconds_left)
```
- Remember the time by which this request must be finished.

```python
    def _converse(self, **kwargs):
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
```
- The one place that really calls Claude (`self.client.converse`).
- If AWS says "busy", wait a little (with a random wobble so many callers don't retry together) and try again. The wait doubles each time, up to 6 seconds.
- If there is not enough time left before the deadline, stop and raise `BedrockThrottled`.
- Any other kind of error is raised straight away.

```python
    def converse_tools(self, system, messages, tool_specs, max_tokens=800):
        resp = self._converse(system=[{"text": system}], messages=messages,
            inferenceConfig={"maxTokens": max_tokens, "temperature": 0},
            toolConfig={"tools": [ {"toolSpec": {...}} for n, s in tool_specs.items() ]})
        return {"stop_reason": resp.get("stopReason"), "message": resp["output"]["message"]}
```
- One agent turn with tools available. We send the instructions (`system`), the conversation (`messages`) and the menu of tools.
- `temperature: 0` means "be as predictable as possible".
- It returns why Claude stopped (`stop_reason`: "tool_use" or "end_turn") and Claude's message.

```python
    def forced_tool(self, system, user_text, name, description, schema, max_tokens=400):
        resp = self._converse(..., toolConfig={"tools": [one tool], "toolChoice": {"tool": {"name": name}}})
        for block in resp["output"]["message"]["content"]:
            tool_use = block.get("toolUse")
            if tool_use and tool_use.get("name") == name:
                return tool_use.get("input") or {}
        raise ValueError(f"model did not call {name}")
```
- Same idea, but only one tool is offered and `toolChoice` forces Claude to use it. The answer is the tool's input: a clean dictionary that matches the schema.
- If Claude somehow didn't call it, raise an error.

## `MemoryClient`: talks to the memory Lambda

```python
class MemoryClient:
    def __init__(self, lambda_client, function_name, max_attempts=6): ...

    def call(self, payload):
        for attempt in range(self.max_attempts):
            try:
                resp = self.client.invoke(FunctionName=self.function_name, Payload=json.dumps(payload).encode())
            except self.client.exceptions.TooManyRequestsException:
                time.sleep(min(2.0, 0.1 * 2**attempt) * random.uniform(0.5, 1.5))
                continue
            body = json.loads(resp["Payload"].read() or b"{}")
            if resp.get("FunctionError") or not body.get("ok", False):
                raise MemoryFailed(...)
            return body.get("result", {})
        raise MemoryBusy(...)
```
- `call` sends a command (like `{"op": "recall", ...}`) to the memory Lambda and returns its result.
- The memory Lambda runs only one copy at a time. If AWS says "too many requests", wait briefly (the wait grows each time) and try again, up to 6 times.
- If the memory Lambda reports an error, raise `MemoryFailed`. If it is still busy after 6 attempts, raise `MemoryBusy` (the workflow then retries the whole step once).

## `Deps`: the toolbox

```python
@dataclass
class Deps:
    settings: Settings
    bedrock: Any
    memory: Any
    ddb: Any
    ses: Any
    secrets: Any = None
```
- A bundle of everything the code needs from the outside world: settings, the Claude client, the memory client, DynamoDB, email, and the secrets store (only for the chaos token).

```python
def build_deps(settings):
    ... Bedrock(boto3.client("bedrock-runtime", ...), settings.model_id)
    ... MemoryClient(boto3.client("lambda", ...), settings.memory_function)
    ... ddb=boto3.resource("dynamodb", ...), ses=boto3.client("sesv2", ...), ...
```
- Creates the real clients with their timeouts (12 s for Claude, 15 s for memory).

```python
_deps = None

def get_deps():
    global _deps
    if _deps is None:
        _deps = build_deps(load_settings())
    return _deps

def set_deps(deps):
    global _deps
    _deps = deps
```
- Build the toolbox the first time it is asked for, then reuse it. `set_deps` lets tests insert a fake toolbox (a fake Claude, fake memory).

---

# 6. `guardrails.py`: three safety checks

## `validate`: check the input

```python
REQUEST_BUDGET_MS = 22_000
USER_ID_RE = re.compile(r"^[A-Za-z0-9_.@-]{1,64}$")
```
- The work budget per request is 22,000 milliseconds (22 s).
- A user id may contain only letters, digits and `_ . @ -`, with 1 to 64 characters.

```python
def validate_user_id(value) -> str:
    user_id = str(value or "").strip()
    if not USER_ID_RE.match(user_id):
        raise InvalidInput("user_id must be 1-64 characters: letters, digits, _ . @ -")
    return user_id
```
- Turn the value into trimmed text; if it does not match the allowed pattern, raise `InvalidInput`.

```python
def validate(state, deps):
    user_id = validate_user_id(state.get("user_id"))
    message = str(state.get("message") or "").strip()
    if not message:
        raise InvalidInput("message is required")
    if len(message) > deps.settings.max_message_chars:
        raise InvalidInput(...)
```
- Check the user id and the message (not empty, at most 2000 characters).

```python
    faults = accept_faults(state, deps, CHAT_FAULTS | TOOL_FAULTS)
```
- If the request asks for a chaos fault, accept it only if it carries the secret token (see `faults.py`).

```python
    max_turns = deps.settings.max_turns
    requested = state.get("max_turns")
    if isinstance(requested, int) and not isinstance(requested, bool) and 1 <= requested < max_turns:
        max_turns = requested
```
- A request may **lower** its turn limit (to between 1 and 4) but never raise it above 5. The `bool` check is there because in Python `True` counts as the number 1.

```python
    return {
        "request_id": str(uuid.uuid4()),
        "user_id": user_id, "message": message,
        "received_at": now_iso(),
        "deadline_ms": int(time.time() * 1000) + REQUEST_BUDGET_MS,
        "turns": 0, "max_turns": max_turns, "done": False, "escalated": False,
        "tools_called": [], "faults": faults,
    }
```
- Build the first state. `uuid4()` makes a random unique id for this request. The deadline is "now plus 22 seconds".

## `guard`: no invented facts

```python
GUARD_MIN_SECONDS = 6.0
FACT_MEMORY = ("long_term", "episodic", "tasks")
LABELS = {"long_term": "facts", "episodic": "past outcomes", "tasks": "tasks"}
```
- Skip the Claude check if under 6 seconds remain. These are the memories that hold facts, and the friendly names to use in messages.

```python
def _safe_answer(missed):
    what = ", ".join(LABELS[m] for m in missed)
    return (f"No record yet. I don't have any stored {what} about that, so I won't guess. "
            "If you tell me, I'll remember it.")
```
- The honest replacement answer, for example "No record yet. I don't have any stored facts about that...".

```python
def guard(state, deps):
    maybe_fail("guard", state)
    memory = state.get("memory") or {}
    answer = state.get("answer") or ""
    needed = [m for m in state.get("route", {}).get("memory", []) if m in FACT_MEMORY]
    missed = [m for m in needed if memory.get(m, {}).get("status") in ("miss", "unavailable")]
    unavailable = [m for m in needed if memory.get(m, {}).get("status") == "unavailable"]
```
- `needed`: the chosen memories that hold facts.
- `missed`: the needed ones that came back empty or failed.
- `unavailable`: the ones that failed outright.

```python
    risky = (missed and len(missed) == len(needed) and not state.get("wrote_memory")
             and not state.get("tool_hits") and not state.get("escalated"))
```
- The answer is "risky" only if **every** needed memory was empty or failed, nothing was saved, no tool found anything, and we did not escalate. In that case, any specific claim in the answer would be invented.

```python
    if risky and answer:
        try:
            left = seconds_left(state)
            if left is not None and left < GUARD_MIN_SECONDS:
                raise TimeoutError("not enough time left for the grounding check")
            verdict = deps.bedrock.forced_tool(load_prompt("grounding.md"), json.dumps({...}), "check_grounding", ..., GROUNDING_SCHEMA)
```
- Ask Claude a second question: "does this answer contain claims that memory doesn't support?". If there isn't time, jump to the backup plan.

```python
            claims = [str(c)[:200] for c in verdict.get("unsupported_claims") or []]
            result = {"checked": True, "replaced": False, "unsupported": claims[:5]}
            if not verdict.get("grounded", True) and claims:
                state["answer"] = _safe_answer(missed)
                result["replaced"] = True
                emit("GuardReplaced")
```
- If Claude says "not grounded", replace the answer with the honest "No record yet" one, and count it as a metric.

```python
        except Exception as exc:
            result = {"checked": False, "replaced": False, "error": type(exc).__name__}
            if "no record" not in answer.lower():
                state["answer"] = _safe_answer(missed)
                result["replaced"] = True
                emit("GuardReplaced")
```
- If the check could not run, play it safe: unless the answer already says "no record", replace it with the honest one.

```python
    if unavailable and "couldn't check" not in state.get("answer", "").lower():
        names = ", ".join(LABELS[m] for m in unavailable)
        state["answer"] = f"{state.get('answer', '').rstrip()}\n\n(Note: I couldn't check your {names} right now.)"
    state["guard"] = result
    return state
```
- If a memory was unavailable, add a note that we could not check it. Save the guard result in the state for the audit log.

## `escalate`: the turn cap or time ran out

```python
def escalate(state, deps):
    emit("Escalation")
    turns = int(state.get("turns", 0))
    reason = ("assistant ran out of time" if state.get("out_of_time")
              else f"assistant stopped after {turns} planning steps")
```
- Count the escalation as a metric and choose the reason text.

```python
    blocked = []
    for task_id in dict.fromkeys(state.get("task_ids") or []):
        try:
            if block_task(state["user_id"], task_id, reason, deps).get("updated"):
                blocked.append(task_id)
        except Exception:
            continue
```
- For each task this request created or completed (duplicates removed by `dict.fromkeys`), mark it `blocked` with the reason. If one fails, skip it and carry on.

```python
    partial = (state.get("answer") or "").strip()
    note = f" Here's what I have so far: {partial}" if partial else ""
    steps = f"{turns} planning step" + ("" if turns == 1 else "s")
    ...
    state["answer"] = f"{lead}{note}{blocked_note} What would you like me to do next?"
    state["escalated"] = True
    state["blocked_tasks"] = blocked
    state["done"] = True
    return state
```
- Build the message, for example "I'm stuck after 5 planning steps and stopped to avoid guessing. ... What would you like me to do next?". No email is sent. It also sets `done` so the loop ends.

---

# 7. `agent.py`: route, fetch memory, one Claude turn

Three functions, called in this order by `run_chat`. Running example: the user asks **"Where is Ravi based?"**.

```python
from common import BedrockThrottled, emit, load_prompt, now_iso
from faults import maybe_fail
from reconcile import format_facts
from store import format_history, list_open_tasks, load_recent, recall_facts_with_labels, recent_episodes
from tools import TOOL_MEMORY, TOOL_SPECS, WRITE_TOOLS, run_tool
```
- Bring in: the "Claude is busy" error, the metric writer, the prompt loader, the clock; the chaos-test switch; the text formatter for facts; the memory readers; and the tool menu and tool runner.

## Part 1: `route` (which memory?)

```python
MEMORY_TYPES = ("short_term", "long_term", "episodic", "tasks")
```
- The four memory names. Round brackets mean the list is fixed.

```python
ROUTE_SCHEMA = {
    "type": "object",
    "properties": {
        "memory": {"type": "array", "items": {"type": "string", "enum": list(MEMORY_TYPES)}, "minItems": 1},
        "reason": {"type": "string"},
    },
    "required": ["memory", "reason"],
}
```
- The "form" Claude must fill in: `memory` is a list of at least one of the four names (`enum` means "must be one of these"), and `reason` is a short text. Both are required.

```python
def route(state: dict, deps) -> dict:
    try:
        maybe_fail("route", state)
        result = deps.bedrock.forced_tool(
            load_prompt("route.md"), state["message"],
            name="route_query",
            description="Declare which memory types are needed to answer this message.",
            schema=ROUTE_SCHEMA,
        )
        fallback = False
```
- `maybe_fail` does nothing normally; a chaos test can use it to break this step on purpose.
- Ask Claude (with the router instructions in `route.md` and the user's message) to fill in the form. For our example the result is `{"memory": ["long_term"], "reason": "asks about a person's location"}`.
- `fallback = False` notes that the router worked.

```python
    except Exception as exc:
        reason = "Claude busy" if isinstance(exc, BedrockThrottled) else "router unavailable"
        result = {"memory": list(MEMORY_TYPES), "reason": f"{reason}; consulting all memory"}
        fallback = True
```
- If asking Claude fails for any reason, do not crash. Use **all four** memories, which is the safe choice, and note that it was a fallback.

```python
    memory = []
    for item in result.get("memory") or []:
        if item in MEMORY_TYPES and item not in memory:
            memory.append(item)
    if not memory:
        memory, fallback = list(MEMORY_TYPES), True
    if fallback:
        emit("RouteFallback")
```
- Do not blindly trust Claude's answer. Keep only real memory names, and no duplicates. If nothing valid is left, use all four. Count fallbacks as a metric.

```python
    state["route"] = {"memory": memory, "reason": str(result.get("reason", ""))[:300], "fallback": fallback}
    return state
```
- Save the decision in the state (the reason is cut to 300 characters). Return the state to the next step.

## Part 2: `fetch_memory` (read it)

```python
def _lookup(memory_type: str, state: dict, deps) -> tuple[list, dict]:
    user_id, message = state["user_id"], state["message"]
    if memory_type == "short_term":
        return load_recent(user_id, deps), {}
    if memory_type == "long_term":
        maybe_fail("memory_lambda", state)
        facts, labels = recall_facts_with_labels(user_id, message, deps)
        return facts, {"labels": labels}
    if memory_type == "episodic":
        items, keys = recent_episodes(user_id, deps)
        return items, {"keys": keys}
    if memory_type == "tasks":
        return list_open_tasks(user_id, deps), {}
    raise ValueError(memory_type)
```
- Reads one memory. It returns two things: the items, and extra information.
- `short_term`: the last 10 chat messages. `long_term`: a ChromaDB search for facts related to the message, plus the existing labels. `episodic`: past outcomes plus their keys. `tasks`: open tasks.
- Any other name is a programming mistake, so raise an error.

```python
def fetch_memory(state: dict, deps) -> dict:
    maybe_fail("fetch_memory", state)
    memory = {}
    for memory_type in state["route"]["memory"]:
        try:
            items, extra = _lookup(memory_type, state, deps)
            memory[memory_type] = {"status": "hit" if items else "miss", "items": items, **extra}
        except Exception as exc:
            memory[memory_type] = {"status": "unavailable", "items": [], "error": type(exc).__name__}
        status = memory[memory_type]["status"]
        if status != "hit":
            emit("MemoryMiss" if status == "miss" else "MemoryUnavailable")
    state["memory"] = memory
    return state
```
- Go through each chosen memory and read it. Three possible outcomes:
  - **hit**: something was found.
  - **miss**: nothing is stored (the answer must say "no record yet").
  - **unavailable**: the read crashed. We record it and carry on instead of failing the chat.
- Misses and failures are counted as metrics. Everything is saved in `state["memory"]`.
- For our example: `memory = {"long_term": {"status": "hit", "items": [the Mumbai fact...], "labels": [...]}}`.

```python
def _episodes(items):  ...  # one text line per past action: "- [time] key=email:ravi Emailed Ravi -> replied (worked)"
def _tasks(items):     ...  # one text line per task: "- task_id=abc 'book flight' status=open due=2026-12-10"
```
- Turn the data into text lines that Claude can read.

```python
def memory_context(memory: dict) -> str:
    renderers = {
        "short_term": ("RECENT CONVERSATION", format_history),
        "long_term": ("LONG-TERM FACTS", format_facts),
        "episodic": ("PAST ACTION OUTCOMES (most recent)", _episodes),
        "tasks": ("OPEN TASKS", _tasks),
    }
```
- A table that says, for each memory type, its heading and the function that turns it into text.

```python
    sections = []
    for memory_type, (title, render) in renderers.items():
        if memory_type not in memory:
            continue
        entry = memory[memory_type]
        if entry["status"] == "hit":
            body = render(entry["items"])
        elif entry["status"] == "miss":
            body = "no record yet"
        else:
            body = "UNAVAILABLE right now (could not be checked). Do not guess; say you couldn't check it."
```
- For each memory that was fetched, write its section. A hit shows the data. A miss says "no record yet". A failure tells Claude not to guess.

```python
        if entry.get("labels"):
            body += "\nExisting fact labels (reuse in save_fact): " + ", ".join(...)
        if entry.get("keys"):
            body += "\nExisting action keys (reuse in store_episode/recall_episodes): " + ", ".join(entry["keys"])
        sections.append(f"## {title}\n{body}")
    return "\n\n".join(sections) if sections else "(no memory consulted)"
```
- Add the existing labels and keys, so Claude can reuse them in a single tool call (this saves a second Claude request, and requests are limited to 10 per minute).
- Join all the sections into one text block.

## Part 3: `agent_turn` (one Claude turn)

```python
MAX_TOOL_RESULT_CHARS = 6000
READ_TOOLS = {"recall_facts", "recall_episodes", "list_open_tasks"}
```
- A tool result is cut at 6000 characters so it cannot flood Claude.
- `READ_TOOLS` are the lookup-only tools. They are limited to the chosen memory (writing tools are not).

```python
def _first_message(state: dict) -> dict:
    text = (
        f"Current time (UTC): {now_iso()}\n\n"
        f"MEMORY (consulted: {', '.join(state['route']['memory'])})\n"
        f"{memory_context(state.get('memory') or {})}\n\n"
        f"USER MESSAGE:\n{state['message']}"
    )
    return {"role": "user", "content": [{"text": text}]}
```
- Builds what Claude reads first: the current time, the memory we fetched, and the user's message, as one "user" message.

```python
def _tool_result(tool_use: dict, state: dict, deps) -> dict:
    name, args = tool_use.get("name", ""), tool_use.get("input") or {}
    memory_type = TOOL_MEMORY.get(name, "unknown")
    record = {"tool": name, "memory": memory_type, "ok": True}
```
- Claude asked for a tool. Get its name and its inputs, find which memory type that tool belongs to, and start a log record.

```python
    consulted = (state.get("route") or {}).get("memory", [])
    if name in READ_TOOLS and memory_type not in consulted:
        record.update(ok=False, blocked=True)
        state.setdefault("tools_called", []).append(record)
        emit("ToolBlocked")
        note = (...)
        payload = json.dumps({"result": {"error": note}})
        return {"toolResult": {"toolUseId": tool_use["toolUseId"], "content": [{"text": payload}], "status": "error"}}
```
- **The routing rule, enforced by code.** If Claude asks for a lookup in a memory the router did not choose, we do not run it. We log it as `blocked` and send Claude an error note ("that memory was not consulted for this question").

```python
    try:
        maybe_fail(f"tool:{name}", state)
        if name not in TOOL_SPECS:
            raise ValueError(f"unknown tool {name}")
        result = run_tool(name, args, state["user_id"], deps)
        status = "success"
```
- Otherwise run the tool. `state["user_id"]` is used, never anything from Claude, so Claude cannot read another user's data.

```python
        if name in WRITE_TOOLS:
            state["wrote_memory"] = True
        if name in READ_TOOLS and result:
            state["tool_hits"] = True
        if name in ("create_task", "complete_task") and isinstance(result, dict) and result.get("task_id"):
            state.setdefault("task_ids", []).append(result["task_id"])
```
- Remember what happened, for the guard and for escalation: did we save something, did a lookup find something, and which tasks did we touch.

```python
    except BedrockThrottled:
        raise
    except Exception as exc:
        result = {"error": f"{name} unavailable right now ({type(exc).__name__}). Do not guess."}
        status = "error"
        record["ok"] = False
```
- If Claude's service is too busy, pass the error upward. For any other tool failure, give Claude an error message ("do not guess") instead of crashing.

```python
    state.setdefault("tools_called", []).append(record)
    payload = json.dumps({"result": result}, default=str)[:MAX_TOOL_RESULT_CHARS]
    return {"toolResult": {"toolUseId": tool_use["toolUseId"], "content": [{"text": payload}], "status": status}}
```
- Log the call and send the result back in the format Claude expects, cut to 6000 characters.

```python
def agent_turn(state: dict, deps) -> dict:
    maybe_fail("agent_turn", state)
    messages = state.get("messages") or [_first_message(state)]
    response = deps.bedrock.converse_tools(load_prompt("system.md"), messages, TOOL_SPECS)
    message = response["message"]
    messages.append(message)
    state["turns"] = int(state.get("turns", 0)) + 1
```
- On the first turn the conversation is just the first message; on later turns it continues the saved list.
- Send it to Claude with the main instructions (`system.md`) and the tool menu. Save Claude's reply and count one turn.

```python
    tool_uses = [b["toolUse"] for b in message.get("content", []) if "toolUse" in b]
    text = "".join(b.get("text", "") for b in message.get("content", [])).strip()
    if text:
        state["answer"] = text
```
- Claude's reply is a list of blocks. Collect the tool requests, and glue the text blocks into the answer.

```python
    if response["stop_reason"] == "tool_use" and tool_uses:
        messages.append({"role": "user", "content": [_tool_result(t, state, deps) for t in tool_uses]})
        state["done"] = False
    else:
        state["done"] = True
    state["messages"] = messages
    return state
```
- If Claude asked for tools: run them, add the results to the conversation, and say "not done". The loop in `workflow.py` calls us again.
- If Claude just wrote an answer: `done = True`, and the loop ends.

---

# 8. `tools.py`: the menu of tools

```python
from store import (complete_task, create_task, list_open_tasks, recall_episodes, recall_facts, save_fact, store_episode)
```
- The real work happens in `store.py`. This file only describes the tools and routes calls.

```python
TOOL_SPECS = {
    "recall_facts": {
        "description": "Semantic recall of long-term facts and preferences (max 5). Newest value wins.",
        "schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
    },
    "save_fact": {... "required": ["text"] ...},
    ...
}
```
- `TOOL_SPECS` is the menu Claude sees. Each tool has a description (when to use it) and a schema (the exact inputs). Only the inputs the spec requires are marked `required`.
- The seven tools: `recall_facts`, `save_fact`, `recall_episodes`, `store_episode`, `list_open_tasks`, plus our two additions `create_task` and `complete_task`.
- `save_fact` also accepts optional `subject`, `attribute` and `value` labels, so Claude can label a fact in the same call.

```python
TOOL_MEMORY = {"recall_facts": "long_term", "save_fact": "long_term", "recall_episodes": "episodic",
               "store_episode": "episodic", "list_open_tasks": "tasks", "create_task": "tasks", "complete_task": "tasks"}
WRITE_TOOLS = {"save_fact", "store_episode", "create_task", "complete_task"}
```
- Which memory each tool belongs to (used for the routing rule and the audit log), and which tools write.

```python
def run_tool(name: str, args: dict, user_id: str, deps):
    if name == "recall_facts":
        return recall_facts(user_id, args.get("query", ""), deps)
    if name == "save_fact":
        return save_fact(user_id, args.get("text", ""), deps,
                         subject=args.get("subject"), attribute=args.get("attribute"), value=args.get("value"))
    ...
    raise ValueError(f"unknown tool {name}")
```
- A switchboard: given a tool name and inputs, call the matching function in `store.py`. The `user_id` is passed in by the code, never by Claude.

---

# 9. `store.py`: reading and writing the four memories

All the database work lives here. Four sections.

## Long-term facts (stored in ChromaDB, through the memory Lambda)

```python
def _label(user_id, text, deps) -> dict:
    existing = deps.memory.call({"op": "labels", "user_id": user_id}).get("labels", [])
    prompt = load_prompt("label_fact.md") + "\n\nExisting labels for this user (reuse when the meaning matches):\n"
    prompt += json.dumps(existing) if existing else "(none yet)"
    try:
        return deps.bedrock.forced_tool(prompt, text, "label_fact", "Label a fact.", LABEL_SCHEMA)
    except Exception:
        return {}
```
- Only used when Claude did not label a fact itself. It asks the memory Lambda for existing labels, then asks Claude to label the new fact as `subject / attribute / value` (for example `ravi / location / Mumbai`), reusing existing labels.
- If this fails, return `{}`. The fact is still saved unlabelled.

```python
def save_fact(user_id, text, deps, subject=None, attribute=None, value=None) -> dict:
    text = str(text or "").strip()
    if not text:
        return {"saved": False, "error": "text is required"}
    if str(subject or "").strip() and str(attribute or "").strip():
        label, labelled_by = {"subject": subject, "attribute": attribute, "value": value or ""}, "inline"
    else:
        label, labelled_by = _label(user_id, text, deps), "separate_call"
    result = deps.memory.call({"op": "save", "user_id": user_id, "text": text, "label": label})
    return {"saved": True, "saved_at": result.get("saved_at"), "label": label, "labelled_by": labelled_by,
            "replaced": [{"text": s["text"], "saved_at": s["saved_at"]} for s in result.get("superseded", [])]}
```
- Save a fact. If Claude supplied the labels, use them (`inline`, no extra Claude call). Otherwise ask for them (`separate_call`).
- Send `{"op": "save", ...}` to the memory Lambda. It replies with the old facts that this one replaced, which we pass back as `replaced`.

```python
def recall_facts_with_labels(user_id, query, deps):
    result = deps.memory.call({"op": "recall", "user_id": user_id, "query": str(query or "")[:1000] or "facts",
                               "k": deps.settings.recall_max, "include_labels": True})
    return reconcile(result.get("matches", [])), result.get("labels", [])

def recall_facts(user_id, query, deps):
    return recall_facts_with_labels(user_id, query, deps)[0]
```
- Search ChromaDB for at most 5 facts related to the query. Then `reconcile` (see section 10) picks the newest value for each topic. The second function returns only the facts.

## Episodes (DynamoDB table `siva-cos-episodes`)

```python
KEY_RE = re.compile(r"^[a-z0-9_]{1,30}:[a-z0-9_]{1,40}$")
RECALL_LIMIT = 5
RECENT_LIMIT = 10
```
- An action key looks like `email:ravi` (verb, colon, object). Recall returns at most 5, and the recent list at most 10.

```python
def store_episode(user_id, action, outcome, success, deps, key=None):
    action, outcome = str(action or "").strip()[:500], str(outcome or "").strip()[:1000]
    if not action or not outcome:
        return {"stored": False, "error": "action and outcome are required"}
    key = _clean(key) or action_key(user_id, action, deps)
    saved_at = now_iso()
    _episodes_table(deps).put_item(Item={"user_id": user_id, "sk": f"{key}#{saved_at}", "action_key": key,
        "action": action, "outcome": outcome, "success": bool(success), "saved_at": saved_at})
    return {"stored": True, "action_key": key, "saved_at": saved_at}
```
- Save "I did this, this happened, did it work?". The row's sort key is `key#time`, so rows for the same kind of action sit together in time order.
- If Claude gave a valid key, use it. Otherwise `action_key` asks Claude for one, or builds a plain fallback key from the words.

```python
def recall_episodes(user_id, action, deps, key=None):
    existing = existing_keys(user_id, deps)
    if not existing:
        return []
    key = _clean(key)
    if key not in existing:
        key = action_key(user_id, action, deps, existing=existing)
    resp = _episodes_table(deps).query(... begins_with(f"{key}#") ..., ScanIndexForward=False, Limit=RECALL_LIMIT)
    return _items(resp)
```
- Look up past outcomes of similar actions. If there are no episodes at all, return empty without calling Claude. Otherwise find the matching key and fetch the newest 5.

```python
def recent_episodes(user_id, deps):
    resp = _episodes_table(deps).query(KeyConditionExpression=Key("user_id").eq(user_id), Limit=200)
    items = sorted(_items(resp), key=lambda e: e.get("saved_at", ""), reverse=True)
    keys = sorted({e["action_key"] for e in items if e.get("action_key")})
    return items[:RECENT_LIMIT], keys
```
- Used by `fetch_memory`: the 10 newest outcomes plus the list of existing keys, with no Claude call.

## Tasks (DynamoDB table `siva-cos-tasks`)

```python
def list_open_tasks(user_id, deps, limit=20):
    resp = _tasks_table(deps).query(KeyConditionExpression=Key("user_id").eq(user_id),
                                    FilterExpression=Attr("status").is_in(list(OPEN_STATUSES)))
    items = [{k: plain(item[k]) for k in TASK_FIELDS if k in item} for item in resp.get("Items", [])]
    items.sort(key=lambda t: t.get("due_at") or "")
    return items[:limit]
```
- All of this user's tasks that are `open` or `blocked`, sorted by due date, at most 20.

```python
def create_task(user_id, title, due_at, deps):
    title = str(title or "").strip()[:200]
    if not title:
        return {"created": False, "error": "title is required"}
    due = str(due_at or "").strip()
    if not DATE_RE.match(due):
        due = (datetime.now(UTC) + timedelta(days=1)).date().isoformat()
    task = {"user_id": user_id, "task_id": uuid.uuid4().hex[:10], "title": title, "status": "open",
            "due_at": due[:25], "followup_count": 0, "created_at": now_iso()}
    _tasks_table(deps).put_item(Item=task)
```
- Create a task with a short random id. If no valid due date was given (it must look like `2026-12-10`), use tomorrow.

```python
def _set_status(user_id, task_id, status, deps, **extra):
    ...
    _tasks_table(deps).update_item(Key={...}, UpdateExpression="SET " + ", ".join(sets),
                                   ConditionExpression="attribute_exists(task_id)", ...)
    ... except ClientError: if ConditionalCheckFailedException: return {"updated": False, "error": "no such task"}

def complete_task(user_id, task_id, deps):  return _set_status(user_id, task_id, "done", deps)
def block_task(user_id, task_id, reason, deps):  return _set_status(user_id, task_id, "blocked", deps, blocked_reason=str(reason)[:300])
```
- Change a task's status. The condition `attribute_exists(task_id)` means "only if the task exists", so you can't invent a task by updating a missing one. `complete_task` sets it to `done` (so follow-ups stop). `block_task` sets it to `blocked` with a reason (used by escalation).

## Short-term sessions (DynamoDB table `siva-cos-sessions`)

```python
KEEP_MESSAGES = 10
TTL_SECONDS = 7 * 24 * 3600

def load_recent(user_id, deps, limit=KEEP_MESSAGES):
    resp = _sessions_table(deps).query(KeyConditionExpression=Key("user_id").eq(user_id),
                                       ScanIndexForward=False, Limit=limit)
    items = [{"role": i["role"], "text": i["text"], "at": i["at"]} for i in resp.get("Items", [])]
    return list(reversed(items))
```
- Fetch the newest 10 chat messages (newest first from the database), then reverse them so they read oldest to newest.

```python
def save_message(user_id, role, text, deps):
    at = now_iso()
    _sessions_table(deps).put_item(Item={"user_id": user_id, "sk": f"{at}#{role}", "role": role,
        "text": str(text)[:4000], "at": at, "expires_at": now_epoch() + TTL_SECONDS})
```
- Save one chat message. `expires_at` is "now plus 7 days". DynamoDB deletes the row by itself after that (a feature called TTL).

```python
def format_history(items):
    return "\n".join(f"- [{i['at']}] {i['role']}: {i['text']}" for i in items)
```
- Turn the messages into text for the prompt.

---

# 10. `reconcile.py`: fresher fact wins

Pure code, no AWS. It takes the raw matches from ChromaDB and decides which value is current.

```python
SYNONYMS = {"place": {"location", "city", "office", "based", "lives", "address", "home", "town", "place", "base"},
            "role": {...}, "manager": {...}, "contact": {...}, "time": {...}}
```
- Groups of words that usually describe the same thing. This is the safety net for "label drift", when Claude labels the same thing differently (`office_city` against `location`).

```python
def _concepts(attribute):
    tokens = {t for t in attribute.split("_") if t}
    found = {name for name, words in SYNONYMS.items() if tokens & words}
    return found or tokens
```
- Split an attribute like `office_city` into words and see which synonym group they belong to (`place`). `&` means "words in common".

```python
def _sort_key(match):
    meta = match.get("metadata") or {}
    return (meta.get("saved_at", ""), match.get("id", ""))
```
- How to sort facts: by saved time, then id.

```python
def reconcile(matches):
    groups = defaultdict(list)
    facts = []
    for m in matches:
        meta = m.get("metadata") or {}
        subject, attribute = meta.get("subject", ""), meta.get("attribute", "")
        if subject and attribute:
            groups[(subject, attribute)].append(m)
        else:
            facts.append(_fact(None, None, [m]))
    for (subject, attribute), items in groups.items():
        facts.append(_fact(subject, attribute, items))
```
- **Layer 1.** Put facts into groups by their labels (`ravi / location`). Unlabelled facts stand alone. Each group becomes one fact.

```python
    by_subject = defaultdict(list)
    for fact in facts:
        if fact["subject"]:
            by_subject[fact["subject"]].append(fact)
    for same_subject in by_subject.values():
        for i, a in enumerate(same_subject):
            for b in same_subject[i + 1:]:
                if _concepts(a["attribute"]) & _concepts(b["attribute"]):
                    newer, older = (a, b) if a["saved_at"] >= b["saved_at"] else (b, a)
                    newer["possible_conflict_with"].append(older["current"])
                    older["superseded_hint"] = newer["current"]
    facts.sort(key=lambda f: f["saved_at"], reverse=True)
    return facts
```
- **Layer 2.** For facts about the same subject, compare every pair. If their attributes mean the same thing, mark the newer one as "possibly replaces" the older, and the older as "older than". Finally sort newest first.

```python
def _fact(subject, attribute, items):
    items = sorted(items, key=_sort_key, reverse=True)
    current, older = items[0], items[1:]
    ...
    return {"subject": subject, "attribute": attribute, "current": current["text"], "value": ...,
            "saved_at": ..., "changed_from": changed_from, "possible_conflict_with": [], "superseded_hint": None}
```
- Within a group, sort newest first. The newest is `current`, and the rest become `changed_from`. If there are no older items in the group but the fact has a `previous_value`, use that for the "changed from" note.
- **The winner is picked by code from the saved time, not by Claude.**

```python
def format_facts(facts):
    for f in facts:
        line = f"- {topic}CURRENT: {f['current']} (saved {f['saved_at']})"
        if f["changed_from"]:
            line += f". CHANGED FROM: {olds}. Use the CURRENT value and mention the change."
        ...
```
- Turns the facts into text lines that say `CURRENT: ...` and `CHANGED FROM: ...`, with an instruction to use the current value and mention the change. That is how the reply says "Ravi's office is currently in Mumbai (updated from Pune)".

---

# 11. `audit.py`: the audit log

```python
def audit(state, deps):
    maybe_fail("audit", state)
    route = state.get("route") or {}
    memory = state.get("memory") or {}
    item = {
        "user_id": state["user_id"],
        "sk": f"{state['received_at']}#{state['request_id']}",
        "kind": "chat",
        "request_id": state["request_id"],
        "message": state["message"][:500],
        "memory_types": route.get("memory", []),
        "route_reason": route.get("reason", ""),
        "route_fallback": bool(route.get("fallback", False)),
        "memory_status": {k: v.get("status", "") for k, v in memory.items()},
        "memory_hits": {k: len(v.get("items") or []) for k, v in memory.items()},
        "tools_called": state.get("tools_called", []),
        "turns": ..., "escalated": ..., "blocked_tasks": ..., "guard": ..., "faults": ..., "created_at": now_iso(),
    }
    deps.ddb.Table(deps.settings.audit_table).put_item(Item=item)
```
- One row per message in the `siva-cos-audit` table. It records which memory types were chosen and why, the hit/miss per memory, every tool call with its memory type, the number of turns, whether it escalated, and the guard result. This answers the score-sheet item "audit log of memory type per query".
- The row key is `time#request_id`, so each user's rows come out in time order.

```python
    save_message(state["user_id"], "user", state["message"], deps)
    save_message(state["user_id"], "assistant", state.get("answer", ""), deps)
```
- Also save the user's message and the assistant's answer as short-term memory.

```python
    emit("ChatCompleted")
    emit("ChatTurns", int(state.get("turns", 0)), "None")
    if state.get("deadline_ms"):
        started_ms = state["deadline_ms"] - REQUEST_BUDGET_MS
        emit("ChatLatencyMs", max(0, int(time.time() * 1000) - started_ms), "Milliseconds")
    state["audited"] = True
    state.pop("messages", None)
    return state
```
- Write the dashboard metrics: completed chats, turns, and how long the request took (now minus the start time, which is the deadline minus 22 s).
- Remove the saved Claude conversation (`messages`) from the state, because it is no longer needed.

## The failure path

```python
DEGRADED_REPLY = "Sorry, I couldn't complete that right now. I haven't guessed anything. Please try again."

def _cause(error):
    cause = error.get("Cause") or ""
    try:
        cause = json.loads(cause).get("errorMessage", cause)
    except (ValueError, AttributeError):
        pass
    return str(cause)[:300]
```
- The honest "sorry" message. `_cause` extracts a readable error message from the error details.

```python
def audit_failure(state, deps):
    error = state.get("error") or {}
    ...
    emit("ChatDegraded")
    if state.get("user_id") and state.get("request_id"):
        deps.ddb.Table(deps.settings.audit_table).put_item(Item={... "kind": "chat_failed", ... "error": ..., "cause": _cause(error), ...})
    return {"request_id": ..., "reply": DEGRADED_REPLY, "degraded": True, "error": ..., ... "escalated": False}
```
- Count a degraded reply. If we know who the user is, write a `chat_failed` row with the error. Then return the honest reply. This is why **no request goes unlogged**.

---

# 12. `faults.py`: chaos-test switches

A chaos test asks the system to fail on purpose at a named step, and checks the rules still hold.

```python
CHAT_FAULTS = {"route", "fetch_memory", "memory_lambda", "agent_turn", "guard", "audit"}
TOOL_FAULTS = {f"tool:{t}" for t in (...)}
SWEEP_FAULTS = {"list_due_tasks", "claim_task", "group_by_user", "send_digest", "audit_sweep"}
```
- The names of the steps where a fault may be injected.

```python
def _chaos_token(deps):
    arn = getattr(deps.settings, "chaos_secret_arn", None)
    if not arn:
        return None
    cached = _token_cache.get(arn)
    if cached is None or time.monotonic() - cached[1] > TOKEN_TTL_SECONDS:
        value = deps.secrets.get_secret_value(SecretId=arn)["SecretString"]
        cached = _token_cache[arn] = (value, time.monotonic())
    return cached[0]
```
- Read the secret token from AWS Secrets Manager, and remember it for 30 seconds so a rotated token takes effect quickly.

```python
def accept_faults(state, deps, allowed):
    supplied = str(state.pop("chaos_token", "") or "")
    requested = state.get("faults") or []
    if not isinstance(requested, list) or not requested:
        return []
    authorised = deps.settings.test_mode
    if not authorised and supplied:
        expected = _chaos_token(deps)
        authorised = bool(expected) and hmac.compare_digest(supplied, expected)
    return [f for f in requested if isinstance(f, str) and f in allowed] if authorised else []
```
- `state.pop("chaos_token")` removes the token from the state at once, so it never gets logged.
- Faults are accepted only if the request carries the correct token (compared in a way that can't be guessed by timing), or if the code is in test mode. Otherwise `faults` is ignored.
- Only faults from the allowed list are kept.

```python
def maybe_fail(step, state):
    if step in (state.get("faults") or []):
        raise InjectedFault(f"injected fault at {step}")
```
- Called at the start of steps. If this step is on the list of faults, raise an error on purpose. Normally the list is empty and nothing happens.

---

# 13. `followups.py`: the hourly job

```python
DUE_STATUSES = ("open", "blocked")
MAX_TASKS_PER_SWEEP = 100
```
- Only `open` or `blocked` tasks get follow-ups, at most 100 per run.

```python
def _audit(deps, user_id, kind, **fields):
    deps.ddb.Table(deps.settings.audit_table).put_item(Item={
        "user_id": user_id, "sk": f"{now_iso()}#{kind}#{uuid.uuid4().hex[:8]}", "kind": kind, "created_at": now_iso(), **fields})
```
- Write one audit row of a given kind (`followup_claim`, `followup_email`, `sweep`, ...) with whatever extra fields are passed.

```python
def list_due_tasks(state, deps):
    faults = accept_faults(state, deps, SWEEP_FAULTS)
    maybe_fail("list_due_tasks", {"faults": faults})
    now = now_iso()
    only = set(state.get("user_ids") or [])
    found = []
    for status in DUE_STATUSES:
        resp = _tasks(deps).query(IndexName="by_status_due",
            KeyConditionExpression=Key("status").eq(status) & Key("due_at").lte(now), Limit=MAX_TASKS_PER_SWEEP)
        for item in resp.get("Items", []):
            if not only or item["user_id"] in only:
                ...
                found.append(task)
```
- Find tasks that are due now or earlier, using a second index (`by_status_due`) that sorts tasks by status and due date. `lte(now)` means "due date less than or equal to now".
- `only` is an optional list of user ids to limit the run (used by tests).

```python
def claim_task(task, deps):
    s = deps.settings
    maybe_fail("claim_task", task)
    now = datetime.now(UTC)
    cutoff = (now - timedelta(seconds=s.followup_window_seconds)).isoformat(timespec="milliseconds")
```
- "Claiming" a task means "I am the one who will remind about it now". `cutoff` is 24 hours ago.

```python
    try:
        resp = _tasks(deps).update_item(
            Key={"user_id": task["user_id"], "task_id": task["task_id"]},
            UpdateExpression="SET last_followup_at = :now, followup_count = if_not_exists(followup_count, :zero) + :one",
            ConditionExpression=("#s IN (:open, :blocked) "
                "AND (attribute_not_exists(last_followup_at) OR last_followup_at < :cutoff) "
                "AND (attribute_not_exists(followup_count) OR followup_count < :max)"),
            ...
            ReturnValues="ALL_NEW")
        result.update(claimed=True, reason="claimed", followup_count=plain(resp["Attributes"]["followup_count"]))
```
- **This is the frequency cap.** It is one database command that does two things at once: it records "reminded now" and adds 1 to the count, **but only if** all of these are true:
  1. the task is open or blocked,
  2. no reminder was sent in the last 24 hours (or never),
  3. fewer than 3 reminders have been sent in total.
- Because the check and the update are one atomic command, two overlapping runs can't both win. That is why a task can't get a duplicate reminder.

```python
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        current = _tasks(deps).get_item(...).get("Item", {})
        count = plain(current.get("followup_count", 0))
        if current.get("status") not in DUE_STATUSES:
            reason = "not_open"
        elif count >= s.followup_max_total:
            reason = "total_cap"
        else:
            reason = "window"
        result.update(claimed=False, reason=reason, followup_count=count)
```
- If the conditions failed, the database refuses. We read the task to find out why: `not_open`, `total_cap` (3 reminders already) or `window` (a reminder went out in the last 24 hours). Other errors are real failures and are raised.

```python
    emit({...}.get(result["reason"], "FollowupSkippedNotOpen"))
    _audit(deps, task["user_id"], "followup_claim", task_id=..., claimed=..., reason=..., followup_count=...)
    return result
```
- Count the outcome as a metric and write an audit row for every claim or skip.

```python
def group_by_user(state, deps):
    ...
    for c in claims:
        if c.get("claimed"):
            by_user.setdefault(c["user_id"], []).append({...})
    return {..., "digests": [{"user_id": u, "tasks": t, "faults": faults} for u, t in sorted(by_user.items())]}
```
- Put the claimed tasks into one bundle per user, so each user gets **one email**.

```python
def send_digest(digest, deps):
    ...
    try:
        maybe_fail("send_digest", digest)
        resp = deps.ses.send_email(FromEmailAddress=s.sender_email, Destination={"ToAddresses": [s.sender_email]}, Content={...})
        result = {"user_id": user_id, "sent": True, ...}
    except Exception as exc:
        result = {"user_id": user_id, "sent": False, ..., "error": type(exc).__name__}
    emit("FollowupEmailSent" if result["sent"] else "FollowupEmailFailed")
    _audit(deps, user_id, "followup_email", sent=result["sent"], ...)
    return result
```
- Send one email through SES. In the SES sandbox, emails can only go to the verified address, so the demo address is used.
- A failed email is logged but **not retried inside the window**. It would rather miss a reminder than nag.

```python
def audit_sweep(state, deps):  ...  # writes a summary row: how many were due, claimed, skipped (window / total cap), emails sent / failed
def audit_sweep_failure(state, deps):  ...  # writes a "sweep_failed" row, so no failure goes unlogged
```
- The summary of each run, and the failure record.

---

# 14. The memory Lambda: `src/memory/handler.py` and `embedding.py`

This is a **separate Lambda** (a Docker image) that holds ChromaDB. Only one copy runs at a time.

```python
MAX_TEXT = 1000
RECALL_MAX = int(os.environ.get("RECALL_MAX", "5"))
_collection = None
```
- Limits: a fact can be up to 1000 characters, and a recall returns at most 5. `_collection` holds the open database, which is created once and reused.

```python
def _get_collection():
    global _collection
    if _collection is None:
        client = chromadb.PersistentClient(path=os.environ["CHROMA_PATH"], settings=Settings(anonymized_telemetry=False))
        _collection = client.get_or_create_collection("facts", embedding_function=get_embedding_function())
    return _collection
```
- Open ChromaDB on the EFS disk (the path comes from an environment variable) the first time, and reuse it afterwards. The collection `facts` is like a table. The embedding function turns text into numbers so that similar meanings can be found.

```python
def _reset():
    global _collection
    _collection = None
```
- If ChromaDB hits an error, the client stays broken. So throw it away and rebuild it on the next call.

```python
def norm_label(value):
    text = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    return text[:MAX_LABEL]
```
- Make labels consistent: `"Office City "` becomes `"office_city"`.

```python
def _where(user_id, **equals):
    conditions = [{"user_id": user_id}] + [{k: v} for k, v in equals.items()]
    return conditions[0] if len(conditions) == 1 else {"$and": conditions}
```
- Builds the filter for a search. It always includes the user id, so one user's facts are never mixed with another's.

### `_save`
```python
    text = str(event.get("text", "")).strip()
    if not text or len(text) > MAX_TEXT:
        return _bad(...)
    user_id = event["user_id"]
    label = event.get("label") or {}
    subject, attribute = norm_label(label.get("subject")), norm_label(label.get("attribute"))
    value = str(label.get("value") or "").strip()[:300]
    saved_at = _now()
    new_id = str(uuid.uuid4())
```
- Check the text, clean the labels, stamp the time, and make a new unique id.

```python
    superseded = []
    if subject and attribute:
        existing = collection.get(where=_where(user_id, subject=subject, attribute=attribute, status="active"), include=[...])
        for fact_id, meta, doc in zip(existing["ids"], existing["metadatas"], existing["documents"]):
            updated = dict(meta)
            updated.update(status="superseded", superseded_by=new_id, superseded_at=saved_at)
            collection.update(ids=[fact_id], metadatas=[updated])
            superseded.append({...})
```
- Find every **active** fact with the same user, subject and attribute (for example, the old "Ravi is in Pune"). Mark each as `superseded`, with a link to the new fact. **Facts are never deleted.**

```python
    metadata = {"user_id": user_id, "saved_at": saved_at, "status": "active", "subject": subject, "attribute": attribute, "value": value}
    if superseded:
        latest = max(superseded, key=lambda s: s["saved_at"])
        metadata.update(previous_value=latest["value"] or latest["text"], previous_saved_at=latest["saved_at"])
    collection.add(ids=[new_id], documents=[text], metadatas=[metadata])
    return {"ok": True, "result": {"id": new_id, "saved_at": saved_at, "superseded": superseded}}
```
- Store the new fact as `active`, with the previous value and its time recorded (this is what makes the "updated from Pune" note possible).

### `_recall`
```python
    k = max(1, min(int(event.get("k", RECALL_MAX)), RECALL_MAX))
    found = collection.query(query_texts=[query], n_results=k, where=_where(user_id))
    matches = [{"id": fid, "text": doc, "metadata": meta, "distance": round(dist, 4), "via": "search"} for ... in zip(...)]
```
- Search for the `k` most similar facts for this user (never more than 5). `k` is kept between 1 and 5 by `max(1, min(...))`.

```python
    have = {m["id"] for m in matches}
    successors = []
    for m in matches:
        nxt = m["metadata"].get("superseded_by")
        if nxt and nxt not in have and nxt not in successors:
            successors.append(nxt)
    while successors:
        got = collection.get(ids=successors[:k], include=["metadatas", "documents"])
        ...
```
- **Important detail.** An old fact such as "Pune" can rank higher in the search than its replacement. So for every match that has been superseded, we also fetch its replacement (and the replacement's replacement, if any). That way the fresher fact is always in the results.

```python
    matches.sort(key=lambda m: m["metadata"].get("saved_at", ""), reverse=True)
    result = {"matches": matches}
    if event.get("include_labels"):
        result["labels"] = _labels(event, collection)["result"]["labels"]
    return {"ok": True, "result": result}
```
- Sort newest first and optionally attach the existing labels.

### `_labels`
- Returns the list of `(subject, attribute)` pairs among this user's active facts (at most 50). Claude reuses them so labels stay consistent.

### `handler`
```python
def handler(event, _context):
    started = time.perf_counter()
    op = event.get("op")
    if op in ("save", "recall", "labels") and not str(event.get("user_id", "")).strip():
        return _bad("user_id is required")
    try:
        collection = _get_collection()
        if op == "save": body = _save(event, collection)
        elif op == "recall": body = _recall(event, collection)
        elif op == "labels": body = _labels(event, collection)
        elif op == "count": body = {"ok": True, "result": {"count": collection.count()}}
        else: body = _bad("op must be save, recall, labels or count")
    except Exception as exc:
        _reset()
        body = _bad(f"{type(exc).__name__}: {exc}"[:300])
    body["handler_ms"] = round((time.perf_counter() - started) * 1000)
    return body
```
- The entry point. `op` is the command: `save`, `recall`, `labels` or `count`. A user id is required for the first three.
- Any error rebuilds the database client and returns an error message instead of crashing.
- It adds `handler_ms` (how long it took).

## `embedding.py`
```python
MODEL_DIR = Path("/opt/models/all-MiniLM-L6-v2")

def get_embedding_function():
    ONNXMiniLM_L6_V2.DOWNLOAD_PATH = MODEL_DIR
    return ONNXMiniLM_L6_V2()
```
- Loads the text-to-numbers model from a folder inside the Docker image. It is baked in because the memory Lambda sits in a VPC with no internet and could not download it.

---

# Quick map for the review

| Score-sheet item | Where the code does it |
|---|---|
| Right memory per query | `agent.py` `route` + `READ_TOOLS` block |
| Fresher fact wins | `memory/handler.py` `_save` (supersede) + `reconcile.py` |
| Timestamped facts | `memory/handler.py` `_save` (`saved_at`) |
| Turn cap and escalation | `workflow.py` loop + `guardrails.py` `escalate` |
| Memory miss: "no record yet" | `agent.py` `memory_context` + `guardrails.py` `guard` |
| No invented facts | `guardrails.py` `guard` |
| Audit log of memory type | `audit.py` `audit` |
| Follow-up frequency cap | `followups.py` `claim_task` |
| No unlogged crash | `workflow.py` `_chat_failed` + `audit.py` `audit_failure` |
| Chaos testing | `faults.py` |
| Resumes across sessions | `store.py` tasks + sessions + episodes in DynamoDB |
