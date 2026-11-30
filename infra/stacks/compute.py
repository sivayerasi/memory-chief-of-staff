"""The two Lambda functions, their permissions, and the hourly follow-up schedule (ADR-018).

- chat function  (`siva-cos-steps`):      API Gateway calls it for POST /api/chat and GET /api/tasks. 29 s limit.
- follow-up function (`siva-cos-followups`): EventBridge calls it every hour. Needs more time (5 min).
Both run the same code (src/steps); each gets only the permissions it uses (CR-3).
"""
from aws_cdk import Duration, RemovalPolicy, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct

from .data import Data
from .paths import STEPS_SRC

MODEL_ID = "us.anthropic.claude-sonnet-4-6"
MODEL_REGIONS = ("us-east-1", "us-east-2", "us-west-2")
SENDER_EMAIL = "sivayerasi2@gmail.com"
MAX_TURNS = 5
CHAT_TIMEOUT_SECONDS = 29      # API Gateway waits at most 30 s
SWEEP_TIMEOUT_MINUTES = 5


class Compute(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, data: Data, memory_function: lambda_.IFunction) -> None:
        super().__init__(scope, construct_id)
        stack = Stack.of(self)
        self._ctx = self.node.try_get_context

        # Chaos token (ADR-014): faults are only accepted from requests carrying this secret.
        self.chaos_secret = secretsmanager.Secret(
            self,
            "ChaosToken",
            secret_name="siva-cos/chaos-token",
            description="Token that authorises fault injection in chaos tests (siva-cos)",
            generate_secret_string=secretsmanager.SecretStringGenerator(exclude_punctuation=True, password_length=40),
            removal_policy=RemovalPolicy.DESTROY,
        )

        env = {
            "MODEL_ID": MODEL_ID,
            "TASKS_TABLE": data.tasks.table_name,
            "EPISODES_TABLE": data.episodes.table_name,
            "AUDIT_TABLE": data.audit.table_name,
            "SESSIONS_TABLE": data.sessions.table_name,
            "MEMORY_FUNCTION": memory_function.function_name,
            "SENDER_EMAIL": SENDER_EMAIL,
            "MAX_TURNS": str(MAX_TURNS),
            "RECALL_MAX": "5",
            "FOLLOWUP_WINDOW_SECONDS": str(self._ctx("followup_window_seconds") or 86400),
            "FOLLOWUP_MAX_TOTAL": str(self._ctx("followup_max_total") or 3),
            "TEST_MODE": str(self._ctx("test_mode") or "false"),
            "CHAOS_SECRET_ARN": self.chaos_secret.secret_arn,
        }

        # The chat function keeps its original ids ("StepsFunction", "StepsLogs") so CloudFormation updates it in place.
        self.function = self._function("StepsFunction", "siva-cos-steps", CHAT_TIMEOUT_SECONDS, env, logs_id="StepsLogs")
        self.sweep_function = self._function(
            "FollowupsFunction", "siva-cos-followups", int(Duration.minutes(SWEEP_TIMEOUT_MINUTES).to_seconds()), env
        )
        self._grant_chat(data, memory_function, stack)
        self._grant_sweep(data, stack)

        events.Rule(
            self,
            "SweepSchedule",
            rule_name="siva-cos-followup-sweep",
            schedule=events.Schedule.rate(Duration.minutes(int(self._ctx("sweep_rate_minutes") or 60))),
            targets=[targets.LambdaFunction(
                self.sweep_function,
                event=events.RuleTargetInput.from_object({"workflow": "sweep"}),
                retry_attempts=0,  # the sweep catches its own errors; an automatic re-run would only repeat work
            )],
        )

    def _function(self, construct_id: str, name: str, timeout_seconds: int, env: dict,
                  logs_id: str | None = None) -> lambda_.Function:
        return lambda_.Function(
            self,
            construct_id,
            function_name=name,
            runtime=lambda_.Runtime.PYTHON_3_12,
            architecture=lambda_.Architecture.ARM_64,
            handler="handler.handler",
            code=lambda_.Code.from_asset(str(STEPS_SRC), exclude=["__pycache__", "*.pyc"]),
            memory_size=512,
            timeout=Duration.seconds(timeout_seconds),
            environment=env,
            log_group=logs.LogGroup(
                self,
                logs_id or f"{construct_id}Logs",
                log_group_name=f"/aws/lambda/{name}",
                retention=logs.RetentionDays.ONE_WEEK,
                removal_policy=RemovalPolicy.DESTROY,
            ),
        )

    # ---------- permissions (CR-2, CR-3: IAM role only, least privilege) ----------
    def _grant_chat(self, data: Data, memory_function: lambda_.IFunction, stack: Stack) -> None:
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
                    *[f"arn:aws:bedrock:{r}::foundation-model/anthropic.claude-sonnet-4-6" for r in MODEL_REGIONS],
                ],
            )
        )

    def _grant_sweep(self, data: Data, stack: Stack) -> None:
        fn = self.sweep_function
        self.chaos_secret.grant_read(fn)
        for table in (data.tasks, data.audit):   # the sweep reads/claims tasks and writes audit records
            table.grant_read_write_data(fn)
        fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["ses:SendEmail"],
                resources=[f"arn:aws:ses:{stack.region}:{stack.account}:identity/{SENDER_EMAIL}"],
            )
        )
