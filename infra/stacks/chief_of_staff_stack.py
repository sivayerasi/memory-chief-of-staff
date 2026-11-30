from aws_cdk import CfnOutput, Stack
from constructs import Construct

from .api import Api
from .compute import Compute
from .data import Data
from .memory import Memory
from .observability import Observability
from .web import Web


class ChiefOfStaffStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        data = Data(self, "Data")
        memory = Memory(self, "Memory")
        # The construct id stays "Orchestration" on purpose: it is part of the AWS resource ids, so keeping it lets
        # CloudFormation update the chat Lambda, log group, chaos secret and schedule in place instead of
        # trying to create same-named copies first (which fails for fixed names).
        compute = Compute(self, "Orchestration", data=data, memory_function=memory.function)
        api = Api(self, "Api", steps_function=compute.function)
        web = Web(self, "Web", http_api=api.http_api)
        Observability(self, "Observability", http_api=api.http_api, steps_function=compute.function,
                      sweep_function=compute.sweep_function, memory_function=memory.function)

        CfnOutput(self, "AppUrl", value=f"https://{web.distribution.distribution_domain_name}")
        CfnOutput(self, "ApiUrl", value=api.http_api.api_endpoint)
        CfnOutput(self, "SweepFunctionName", value=compute.sweep_function.function_name)
        CfnOutput(self, "AuditTable", value=data.audit.table_name)
        CfnOutput(self, "ChaosSecretArn", value=compute.chaos_secret.secret_arn)
        CfnOutput(self, "DashboardUrl", value=(
            f"https://{self.region}.console.aws.amazon.com/cloudwatch/home?region={self.region}"
            "#dashboards/dashboard/siva-cos-chief-of-staff"))
