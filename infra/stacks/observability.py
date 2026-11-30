"""CloudWatch dashboard + alarms on emitted metrics (ADR-013, stretch +1)."""
from aws_cdk import Duration
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subs
from aws_cdk import aws_stepfunctions as sfn
from constructs import Construct

NAMESPACE = "SivaCos/ChiefOfStaff"
DIMS = {"Service": "chief-of-staff"}
FIVE_MIN = Duration.minutes(5)
ALARM_EMAIL = "sivayerasi2@gmail.com"


def _m(name: str, stat: str = "Sum", label: str | None = None) -> cw.Metric:
    return cw.Metric(namespace=NAMESPACE, metric_name=name, dimensions_map=DIMS, statistic=stat,
                     period=FIVE_MIN, label=label or name)


class Observability(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, chat: sfn.StateMachine, sweep: sfn.StateMachine,
                 steps_function: lambda_.Function, memory_function: lambda_.Function) -> None:
        super().__init__(scope, construct_id)

        topic = sns.Topic(self, "AlarmTopic", topic_name="siva-cos-alarms", display_name="siva-cos alarms")
        topic.add_subscription(subs.EmailSubscription(ALARM_EMAIL))  # AWS emails a confirmation link once
        notify = cw_actions.SnsAction(topic)

        chat_failures = cw.MathExpression(
            expression="failed + timedout",
            using_metrics={"failed": chat.metric_failed(period=FIVE_MIN),
                           "timedout": chat.metric_timed_out(period=FIVE_MIN)},
            label="Chat executions failed or timed out",
            period=FIVE_MIN,
        )
        alarms = [
            cw.Alarm(self, "ChatFailuresAlarm", alarm_name="siva-cos-chat-failures", metric=chat_failures,
                     threshold=1, evaluation_periods=1,
                     comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                     alarm_description="A chat request failed or hit the 29 s limit (users saw an error)."),
            cw.Alarm(self, "LambdaErrorsAlarm", alarm_name="siva-cos-lambda-errors",
                     metric=cw.MathExpression(
                         expression="steps + memory",
                         using_metrics={"steps": steps_function.metric_errors(period=FIVE_MIN),
                                        "memory": memory_function.metric_errors(period=FIVE_MIN)},
                         label="Lambda errors", period=FIVE_MIN),
                     threshold=5, evaluation_periods=1,
                     comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                     alarm_description="5+ Lambda errors in 5 minutes."),
            cw.Alarm(self, "DegradedRepliesAlarm", alarm_name="siva-cos-degraded-replies",
                     metric=_m("ChatDegraded"), threshold=3, evaluation_periods=1,
                     comparison_operator=cw.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                     alarm_description="3+ 'couldn't complete that' replies in 5 minutes (e.g. Claude quota)."),
        ]
        for alarm in alarms:
            alarm.add_alarm_action(notify)

        dash = cw.Dashboard(self, "Dashboard", dashboard_name="siva-cos-chief-of-staff")
        dash.add_widgets(
            cw.TextWidget(markdown="# siva-cos Chief of Staff\nChat, memory, follow-ups and errors. "
                                   "Alarms email sivayerasi2@gmail.com.", width=24, height=2),
        )
        dash.add_widgets(
            cw.GraphWidget(title="Chat requests", width=8, left=[
                chat.metric_started(period=FIVE_MIN, label="started"),
                chat.metric_succeeded(period=FIVE_MIN, label="succeeded"),
                _m("ChatDegraded", label="degraded replies"),
                chat_failures]),
            cw.GraphWidget(title="Chat latency (ms)", width=8, left=[
                _m("ChatLatencyMs", "p50", "p50"), _m("ChatLatencyMs", "p95", "p95")],
                left_annotations=[cw.HorizontalAnnotation(value=10_000, label="target p95 10 s"),
                                  cw.HorizontalAnnotation(value=30_000, label="API limit 30 s")]),
            cw.GraphWidget(title="Memory", width=8, left=[
                _m("MemoryMiss", label="miss (no record yet)"), _m("MemoryUnavailable", label="unavailable"),
                _m("RouteFallback", label="route fallback")]),
        )
        dash.add_widgets(
            cw.GraphWidget(title="Guardrails", width=8, left=[
                _m("Escalation", label="turn-cap escalations"), _m("GuardReplaced", label="invented facts blocked"),
                _m("ChatTurns", "Average", "avg turns")]),
            cw.GraphWidget(title="Follow-ups (frequency cap)", width=8, left=[
                _m("FollowupEmailSent", label="emails sent"), _m("FollowupClaimed", label="claimed"),
                _m("FollowupSkippedWindow", label="skipped: 24 h window"),
                _m("FollowupSkippedTotalCap", label="skipped: total cap"),
                _m("FollowupEmailFailed", label="email failed"), _m("SweepFailed", label="sweep failed")]),
            cw.GraphWidget(title="Lambda + Step Functions health", width=8, left=[
                steps_function.metric_errors(period=FIVE_MIN, label="steps errors"),
                memory_function.metric_errors(period=FIVE_MIN, label="memory errors"),
                memory_function.metric_throttles(period=FIVE_MIN, label="memory throttles (1 copy)"),
                sweep.metric_failed(period=FIVE_MIN, label="sweep executions failed")]),
        )
        dash.add_widgets(cw.AlarmStatusWidget(title="Alarms", alarms=alarms, width=24, height=3))
