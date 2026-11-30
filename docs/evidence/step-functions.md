# Step Functions orchestration (stretch: Retry/Catch)

Exported from the deployed stack (account 705229834629, us-east-1).

## `siva-cos-chat` (EXPRESS)

9 Task states · 9 with Retry · 9 with Catch

| State | Type | Retry | Catch |
|---|---|---|---|
| Validate | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | InvalidInput → ParseInvalidInput; States.ALL → AuditFailure |
| Route | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditFailure |
| FetchMemory | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditFailure |
| AgentTurn | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditFailure |
| DoneOrTurnCap | Choice | — | — |
| Guard | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditFailure |
| Escalate | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditFailure |
| AuditFailure | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → DegradedReply |
| Audit | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditFailure |
| Reply | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditFailure |
| DegradedReply | Pass | — | — |
| ParseInvalidInput | Pass | — | — |
| InvalidInputReply | Pass | — | — |

<details><summary>Full definition (ASL)</summary>

```json
{
  "StartAt": "Validate",
  "States": {
    "Validate": {
      "Next": "Route",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "InvalidInput"
          ],
          "ResultPath": "$.error",
          "Next": "ParseInvalidInput"
        },
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 5,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "validate",
        "state.$": "$"
      }
    },
    "Route": {
      "Next": "FetchMemory",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 20,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "route",
        "state.$": "$"
      }
    },
    "FetchMemory": {
      "Next": "AgentTurn",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 20,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "fetch_memory",
        "state.$": "$"
      }
    },
    "AgentTurn": {
      "Next": "DoneOrTurnCap",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 20,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "agent_turn",
        "state.$": "$"
      }
    },
    "DoneOrTurnCap": {
      "Type": "Choice",
      "Choices": [
        {
          "Variable": "$.done",
          "BooleanEquals": true,
          "Next": "Guard"
        },
        {
          "Variable": "$.turns",
          "NumericGreaterThanEqualsPath": "$.max_turns",
          "Next": "Escalate"
        }
      ],
      "Default": "AgentTurn"
    },
    "Guard": {
      "Next": "Audit",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 5,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "guard",
        "state.$": "$"
      }
    },
    "Escalate": {
      "Next": "Guard",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 5,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "escalate",
        "state.$": "$"
      }
    },
    "AuditFailure": {
      "End": true,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.auditFailureError",
          "Next": "DegradedReply"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 5,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "audit_failure",
        "state.$": "$"
      }
    },
    "Audit": {
      "Next": "Reply",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 5,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "audit",
        "state.$": "$"
      }
    },
    "Reply": {
      "End": true,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 5,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "reply",
        "state.$": "$"
      }
    },
    "DegradedReply": {
      "Type": "Pass",
      "Parameters": {
        "reply": "Sorry, I couldn't complete that right now. I haven't guessed anything. Please try again.",
        "degraded": true,
        "error.$": "$.error.Error"
      },
      "End": true
    },
    "ParseInvalidInput": {
      "Type": "Pass",
      "Parameters": {
        "cause.$": "States.StringToJson($.error.Cause)"
      },
      "Next": "InvalidInputReply"
    },
    "InvalidInputReply": {
      "Type": "Pass",
      "Parameters": {
        "reply": "Invalid input. Please send a user id and a message.",
        "invalid": true,
        "detail.$": "$.cause.errorMessage"
      },
      "End": true
    }
  },
  "TimeoutSeconds": 29
}
```

</details>

## `siva-cos-sweep` (STANDARD)

6 Task states · 6 with Retry · 6 with Catch

| State | Type | Retry | Catch |
|---|---|---|---|
| ListDueTasks | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditSweepFailure |
| ClaimEach | Map | — | States.ALL → AuditSweepFailure |
| ClaimEach › ClaimTask | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | — |
| GroupByUser | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditSweepFailure |
| SendEach | Map | — | States.ALL → AuditSweepFailure |
| SendEach › SendDigest | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | — |
| AuditSweep | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → AuditSweepFailure |
| AuditSweepFailure | Task | Lambda.ClientExecutionTimeoutException, Lambda.ServiceException, Lambda.AWSLambdaException, Lambda.SdkClientException ×6; MemoryBusy ×1 | States.ALL → SweepFailed |
| SweepFailed | Pass | — | — |

<details><summary>Full definition (ASL)</summary>

```json
{
  "StartAt": "ListDueTasks",
  "States": {
    "ListDueTasks": {
      "Next": "ClaimEach",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditSweepFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 20,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "list_due_tasks",
        "state.$": "$"
      }
    },
    "ClaimEach": {
      "Type": "Map",
      "ResultPath": "$.claims",
      "Next": "GroupByUser",
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditSweepFailure"
        }
      ],
      "ItemsPath": "$.tasks",
      "ItemProcessor": {
        "ProcessorConfig": {
          "Mode": "INLINE"
        },
        "StartAt": "ClaimTask",
        "States": {
          "ClaimTask": {
            "End": true,
            "Retry": [
              {
                "ErrorEquals": [
                  "Lambda.ClientExecutionTimeoutException",
                  "Lambda.ServiceException",
                  "Lambda.AWSLambdaException",
                  "Lambda.SdkClientException"
                ],
                "IntervalSeconds": 2,
                "MaxAttempts": 6,
                "BackoffRate": 2
              },
              {
                "ErrorEquals": [
                  "MemoryBusy"
                ],
                "IntervalSeconds": 1,
                "MaxAttempts": 1,
                "BackoffRate": 2
              }
            ],
            "Type": "Task",
            "TimeoutSeconds": 10,
            "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
            "Parameters": {
              "action": "claim_task",
              "state.$": "$"
            }
          }
        }
      },
      "MaxConcurrency": 5
    },
    "GroupByUser": {
      "Next": "SendEach",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditSweepFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 10,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "group_by_user",
        "state.$": "$"
      }
    },
    "SendEach": {
      "Type": "Map",
      "ResultPath": "$.sent",
      "Next": "AuditSweep",
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditSweepFailure"
        }
      ],
      "ItemsPath": "$.digests",
      "ItemProcessor": {
        "ProcessorConfig": {
          "Mode": "INLINE"
        },
        "StartAt": "SendDigest",
        "States": {
          "SendDigest": {
            "End": true,
            "Retry": [
              {
                "ErrorEquals": [
                  "Lambda.ClientExecutionTimeoutException",
                  "Lambda.ServiceException",
                  "Lambda.AWSLambdaException",
                  "Lambda.SdkClientException"
                ],
                "IntervalSeconds": 2,
                "MaxAttempts": 6,
                "BackoffRate": 2
              },
              {
                "ErrorEquals": [
                  "MemoryBusy"
                ],
                "IntervalSeconds": 1,
                "MaxAttempts": 1,
                "BackoffRate": 2
              }
            ],
            "Type": "Task",
            "TimeoutSeconds": 20,
            "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
            "Parameters": {
              "action": "send_digest",
              "state.$": "$"
            }
          }
        }
      },
      "MaxConcurrency": 1
    },
    "AuditSweep": {
      "End": true,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AuditSweepFailure"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 10,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "audit_sweep",
        "state.$": "$"
      }
    },
    "AuditSweepFailure": {
      "Next": "SweepFailed",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.ClientExecutionTimeoutException",
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 6,
          "BackoffRate": 2
        },
        {
          "ErrorEquals": [
            "MemoryBusy"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 1,
          "BackoffRate": 2
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.auditFailureError",
          "Next": "SweepFailed"
        }
      ],
      "Type": "Task",
      "TimeoutSeconds": 10,
      "Resource": "arn:aws:lambda:us-east-1:705229834629:function:siva-cos-steps",
      "Parameters": {
        "action": "audit_sweep_failure",
        "state.$": "$"
      }
    },
    "SweepFailed": {
      "Type": "Pass",
      "Parameters": {
        "failed": true,
        "error.$": "$.error.Error"
      },
      "End": true
    }
  },
  "TimeoutSeconds": 300
}
```

</details>
