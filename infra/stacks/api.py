"""HTTP API: POST /api/chat -> Step Functions (sync), GET /api/tasks -> steps Lambda (ADR-005, ADR-015)."""
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_stepfunctions as sfn
from constructs import Construct

RATE_LIMIT = 5
BURST_LIMIT = 10


class Api(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        chat: sfn.IStateMachine,
        steps_function: lambda_.IFunction,
    ) -> None:
        super().__init__(scope, construct_id)

        self.http_api = apigw.HttpApi(self, "HttpApi", api_name="siva-cos-api")

        self.http_api.add_routes(
            path="/api/chat",
            methods=[apigw.HttpMethod.POST],
            integration=integrations.HttpStepFunctionsIntegration(
                "ChatIntegration",
                state_machine=chat,
                subtype=apigw.HttpIntegrationSubtype.STEPFUNCTIONS_START_SYNC_EXECUTION,
                # The default mapping omits Input, so the request body must be passed explicitly.
                parameter_mapping=apigw.ParameterMapping()
                .custom("StateMachineArn", chat.state_machine_arn)
                .custom("Input", "$request.body"),
            ),
        )
        self.http_api.add_routes(
            path="/api/tasks",
            methods=[apigw.HttpMethod.GET],
            integration=integrations.HttpLambdaIntegration("TasksIntegration", steps_function),
        )
        self.http_api.add_routes(
            path="/api/session/reset",
            methods=[apigw.HttpMethod.POST],
            integration=integrations.HttpLambdaIntegration("ResetIntegration", steps_function),
        )

        # Cost guard (R7): throttle the unauthenticated API.
        stage = self.http_api.default_stage.node.default_child
        stage.default_route_settings = apigw.CfnStage.RouteSettingsProperty(
            throttling_rate_limit=RATE_LIMIT, throttling_burst_limit=BURST_LIMIT
        )
