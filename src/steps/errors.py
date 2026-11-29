"""Exception class names become Step Functions error names (used in Retry/Catch)."""


class InvalidInput(Exception):
    """Bad request data. Not retried; caught as InvalidInput."""


class BedrockThrottled(Exception):
    """Bedrock is busy. Retried by the state machine."""


class MemoryBusy(Exception):
    """Memory Lambda still throttled after client-side retries. Retried by the state machine."""


class MemoryFailed(Exception):
    """Memory Lambda returned an error."""


class InjectedFault(Exception):
    """Chaos test fault (TEST_MODE only, ADR-014)."""
