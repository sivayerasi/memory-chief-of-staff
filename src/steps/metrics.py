"""CloudWatch metrics via Embedded Metric Format (EMF): one JSON log line per metric, no API calls.

CloudWatch Logs turns these lines into metrics in namespace SivaCos/ChiefOfStaff (ADR-013).
"""
import json
import time

NAMESPACE = "SivaCos/ChiefOfStaff"
SERVICE = "chief-of-staff"


def emit(name: str, value: float = 1, unit: str = "Count") -> None:
    print(json.dumps({
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [{
                "Namespace": NAMESPACE,
                "Dimensions": [["Service"]],
                "Metrics": [{"Name": name, "Unit": unit}],
            }],
        },
        "Service": SERVICE,
        name: value,
    }))
