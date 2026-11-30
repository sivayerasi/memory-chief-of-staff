"""HTTP API: POST /api/chat and GET /api/tasks -> the chat Lambda (ADR-018, ADR-015)."""
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

RATE_LIMIT = 5
BURST_LIMIT = 10


class Api(Construct):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        steps_function: lambda_.IFunction,
    ) -> None:
        super().__init__(scope, construct_id)

        self.http_api = apigw.HttpApi(self, "HttpApi", api_name="siva-cos-api")

        # One Lambda handles the chat request end to end (ADR-018). The API waits at most 30 s.
        self.http_api.add_routes(
            path="/api/chat",
            methods=[apigw.HttpMethod.POST],
            # New id on purpose: AWS cannot change an existing Step Functions integration into a Lambda one in place.
            integration=integrations.HttpLambdaIntegration("ChatLambdaIntegration", steps_function),
        )
        self.http_api.add_routes(
            path="/api/tasks",
            methods=[apigw.HttpMethod.GET],
            integration=integrations.HttpLambdaIntegration("TasksIntegration", steps_function),
        )

        # Cost guard (R7): throttle the unauthenticated API.
        stage = self.http_api.default_stage.node.default_child
        stage.default_route_settings = apigw.CfnStage.RouteSettingsProperty(
            throttling_rate_limit=RATE_LIMIT, throttling_burst_limit=BURST_LIMIT
        )
