"""DynamoDB tables (ADR-007). On-demand, encrypted by default, deleted with the stack."""
from aws_cdk import RemovalPolicy
from aws_cdk import aws_dynamodb as ddb
from constructs import Construct


def _key(name: str) -> ddb.Attribute:
    return ddb.Attribute(name=name, type=ddb.AttributeType.STRING)


class Data(Construct):
    def __init__(self, scope: Construct, construct_id: str) -> None:
        super().__init__(scope, construct_id)

        common = {"removal_policy": RemovalPolicy.DESTROY}

        # Open tasks. GSI lets the sweep find every open task across users.
        self.tasks = ddb.TableV2(
            self,
            "Tasks",
            table_name="siva-cos-tasks",
            partition_key=_key("user_id"),
            sort_key=_key("task_id"),
            global_secondary_indexes=[
                ddb.GlobalSecondaryIndexPropsV2(
                    index_name="by_status_due",
                    partition_key=_key("status"),
                    sort_key=_key("due_at"),
                )
            ],
            **common,
        )

        # Episodic memory: action + outcome + success (ADR-006).
        self.episodes = ddb.TableV2(
            self,
            "Episodes",
            table_name="siva-cos-episodes",
            partition_key=_key("user_id"),
            sort_key=_key("sk"),  # "<action_key>#<saved_at>"
            **common,
        )

        # Audit log: memory type(s) consulted per query, tool calls, sweep decisions.
        self.audit = ddb.TableV2(
            self,
            "Audit",
            table_name="siva-cos-audit",
            partition_key=_key("user_id"),
            sort_key=_key("sk"),  # "<ts>#<request_id>"
            **common,
        )

        # Short-term memory persisted across sessions: last turns, auto-expire (ADR-008).
        self.sessions = ddb.TableV2(
            self,
            "Sessions",
            table_name="siva-cos-sessions",
            partition_key=_key("user_id"),
            sort_key=_key("sk"),  # "<ts>#<role>"
            time_to_live_attribute="expires_at",
            **common,
        )
