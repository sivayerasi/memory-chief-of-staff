"""Steps Lambda + Step Functions (chat, sweep) + EventBridge schedule (ADR-004, ADR-005)."""
from aws_cdk import Duration, RemovalPolicy, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as secretsmanager
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from constructs import Construct

from .data import Data
from .paths import STEPS_SRC

MODEL_ID = "us.anthropic.claude-sonnet-4-6"
MODEL_REGIONS = ("us-east-1", "us-east-2", "us-west-2")
SENDER_EMAIL = "sivayerasi2@gmail.com"
MAX_TURNS = 5

# Errors worth one more try inside a step. Claude throttling is retried inside the Lambda with a
# deadline (clients/bedrock.py), so it is not retried again here (that could overrun the 30 s API limit).
RETRYABLE = ["MemoryBusy"]


class Orchestration(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        data: Data,
        memory_function: lambda_.IFunction,
    ) -> None:
        super().__init__(scope, construct_id)
        stack = Stack.of(self)
        ctx = self.node.try_get_context

        # Chaos token (ADR-014): faults are only accepted from requests carrying this secret.
        self.chaos_secret = secretsmanager.Secret(
            self,
            "ChaosToken",
            secret_name="siva-cos/chaos-token",
            description="Token that authorises fault injection in chaos tests (siva-cos)",
            generate_secret_string=secretsmanager.SecretStringGenerator(exclude_punctuation=True, password_length=40),
            removal_policy=RemovalPolicy.DESTROY,
        )

        self.function = lambda_.Function(
            self,
            "StepsFunction",
            function_name="siva-cos-steps",
            runtime=lambda_.Runtime.PYTHON_3_12,
            architecture=lambda_.Architecture.ARM_64,
            handler="handler.handler",
            code=lambda_.Code.from_asset(str(STEPS_SRC), exclude=["__pycache__", "*.pyc"]),
            memory_size=512,
            timeout=Duration.seconds(25),
            environment={
                "MODEL_ID": MODEL_ID,
                "TASKS_TABLE": data.tasks.table_name,
                "EPISODES_TABLE": data.episodes.table_name,
                "AUDIT_TABLE": data.audit.table_name,
                "SESSIONS_TABLE": data.sessions.table_name,
                "MEMORY_FUNCTION": memory_function.function_name,
                "SENDER_EMAIL": SENDER_EMAIL,
                "MAX_TURNS": str(MAX_TURNS),
                "RECALL_MAX": "5",
                "FOLLOWUP_WINDOW_SECONDS": str(ctx("followup_window_seconds") or 86400),
                "FOLLOWUP_MAX_TOTAL": str(ctx("followup_max_total") or 3),
                "TEST_MODE": str(ctx("test_mode") or "false"),
                "CHAOS_SECRET_ARN": self.chaos_secret.secret_arn,
            },
            log_group=logs.LogGroup(
                self,
                "StepsLogs",
                log_group_name="/aws/lambda/siva-cos-steps",
                retention=logs.RetentionDays.ONE_WEEK,
                removal_policy=RemovalPolicy.DESTROY,
            ),
        )
        self._grant(data, memory_function, stack)

        self.chat = self._chat_state_machine()
        self.sweep = self._sweep_state_machine()

        events.Rule(
            self,
            "SweepSchedule",
            rule_name="siva-cos-followup-sweep",
            schedule=events.Schedule.rate(Duration.minutes(int(ctx("sweep_rate_minutes") or 60))),
            targets=[targets.SfnStateMachine(self.sweep)],
        )

    # ---------- permissions (CR-2, CR-3: IAM role only, least privilege) ----------
    def _grant(self, data: Data, memory_function: lambda_.IFunction, stack: Stack) -> None:
        fn = self.function
        self.chaos_secret.grant_read(fn)
        for table in (data.tasks, data.episodes, data.audit, data.sessions):
            table.grant_read_write_data(fn)
        memory_function.grant_invoke(fn)
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel"],
                resources=[
                    f"arn:aws:bedrock:{stack.region}:{stack.account}:inference-profile/{MODEL_ID}",
                    *[
                        f"arn:aws:bedrock:{r}::foundation-model/anthropic.claude-sonnet-4-6"
                        for r in MODEL_REGIONS
                    ],
                ],
            )
        )
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ses:SendEmail"],
                resources=[f"arn:aws:ses:{stack.region}:{stack.account}:identity/{SENDER_EMAIL}"],
            )
        )

    def _step(self, name: str, action: str, timeout_s: int = 20) -> tasks.LambdaInvoke:
        step = tasks.LambdaInvoke(
            self,
            name,
            lambda_function=self.function,
            payload=sfn.TaskInput.from_object({"action": action, "state": sfn.JsonPath.entire_payload}),
            payload_response_only=True,
            retry_on_service_exceptions=True,
            task_timeout=sfn.Timeout.duration(Duration.seconds(timeout_s)),
        )
        step.add_retry(errors=RETRYABLE, interval=Duration.seconds(1), max_attempts=1, backoff_rate=2.0)
        return step

    # ---------- chat: Express, synchronous ----------
    def _chat_state_machine(self) -> sfn.StateMachine:
        # Return only the friendly validation message, never the Lambda stack trace.
        invalid = sfn.Pass(
            self,
            "ParseInvalidInput",
            parameters={"cause.$": "States.StringToJson($.error.Cause)"},
        ).next(
            sfn.Pass(
                self,
                "InvalidInputReply",
                parameters={
                    "reply": "Invalid input. Please send a user id and a message.",
                    "invalid": True,
                    "detail.$": "$.cause.errorMessage",
                },
            )
        )
        degraded = sfn.Pass(
            self,
            "DegradedReply",
            parameters={
                "reply": "Sorry, I couldn't complete that right now. I haven't guessed anything. Please try again.",
                "degraded": True,
                "error.$": "$.error.Error",
            },
        )
        # Any failed step: log the failure (so no request goes unlogged), then reply honestly.
        # If even that fails, fall back to the static reply above.
        audit_failure = self._step("AuditFailure", "audit_failure", timeout_s=5)
        audit_failure.add_catch(degraded, errors=["States.ALL"], result_path="$.auditFailureError")

        validate = self._step("Validate", "validate", timeout_s=5)
        route = self._step("Route", "route")
        fetch = self._step("FetchMemory", "fetch_memory")
        agent_turn = self._step("AgentTurn", "agent_turn")
        escalate = self._step("Escalate", "escalate", timeout_s=5)
        guard = self._step("Guard", "guard", timeout_s=5)
        audit = self._step("Audit", "audit", timeout_s=5)
        reply = self._step("Reply", "reply", timeout_s=5)

        validate.add_catch(invalid, errors=["InvalidInput"], result_path="$.error")
        for step in (validate, route, fetch, agent_turn, escalate, guard, audit, reply):
            step.add_catch(audit_failure, errors=["States.ALL"], result_path="$.error")

        loop = (
            sfn.Choice(self, "DoneOrTurnCap")
            .when(sfn.Condition.boolean_equals("$.done", True), guard)
            .when(sfn.Condition.number_greater_than_equals_json_path("$.turns", "$.max_turns"), escalate)
            .otherwise(agent_turn)
        )
        validate.next(route)
        route.next(fetch)
        fetch.next(agent_turn)
        agent_turn.next(loop)
        escalate.next(guard)
        guard.next(audit)
        audit.next(reply)

        return sfn.StateMachine(
            self,
            "ChatStateMachine",
            state_machine_name="siva-cos-chat",
            state_machine_type=sfn.StateMachineType.EXPRESS,
            definition_body=sfn.DefinitionBody.from_chainable(validate),
            timeout=Duration.seconds(29),
            logs=sfn.LogOptions(
                destination=logs.LogGroup(
                    self,
                    "ChatLogs",
                    log_group_name="/aws/vendedlogs/states/siva-cos-chat",
                    retention=logs.RetentionDays.ONE_WEEK,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
                level=sfn.LogLevel.ALL,
                include_execution_data=True,
            ),
        )

    # ---------- follow-up sweep: Standard (visible history) ----------
    def _sweep_state_machine(self) -> sfn.StateMachine:
        failed = sfn.Pass(self, "SweepFailed", parameters={"failed": True, "logged": True})
        audit_failure = self._step("AuditSweepFailure", "audit_sweep_failure", timeout_s=10)
        audit_failure.add_catch(failed, errors=["States.ALL"], result_path="$.auditFailureError")
        audit_failure.next(failed)

        list_due = self._step("ListDueTasks", "list_due_tasks")
        claim_each = sfn.Map(self, "ClaimEach", items_path="$.tasks", result_path="$.claims", max_concurrency=5)
        claim_each.item_processor(self._step("ClaimTask", "claim_task", timeout_s=10))
        group = self._step("GroupByUser", "group_by_user", timeout_s=10)
        send_each = sfn.Map(self, "SendEach", items_path="$.digests", result_path="$.sent", max_concurrency=1)
        send_each.item_processor(self._step("SendDigest", "send_digest"))
        audit = self._step("AuditSweep", "audit_sweep", timeout_s=10)

        for state in (list_due, claim_each, group, send_each, audit):
            state.add_catch(audit_failure, errors=["States.ALL"], result_path="$.error")

        list_due.next(claim_each)
        claim_each.next(group)
        group.next(send_each)
        send_each.next(audit)

        return sfn.StateMachine(
            self,
            "SweepStateMachine",
            state_machine_name="siva-cos-sweep",
            state_machine_type=sfn.StateMachineType.STANDARD,
            definition_body=sfn.DefinitionBody.from_chainable(list_due),
            timeout=Duration.minutes(5),
        )
