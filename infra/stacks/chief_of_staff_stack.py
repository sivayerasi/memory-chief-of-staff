from aws_cdk import CfnOutput, Stack
from constructs import Construct

from .api import Api
from .data import Data
from .memory import Memory
from .orchestration import Orchestration
from .web import Web


class ChiefOfStaffStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        data = Data(self, "Data")
        memory = Memory(self, "Memory")
        orchestration = Orchestration(self, "Orchestration", data=data, memory_function=memory.function)
        api = Api(self, "Api", chat=orchestration.chat, steps_function=orchestration.function)
        web = Web(self, "Web", http_api=api.http_api)

        CfnOutput(self, "AppUrl", value=f"https://{web.distribution.distribution_domain_name}")
        CfnOutput(self, "ApiUrl", value=api.http_api.api_endpoint)
        CfnOutput(self, "ChatStateMachineArn", value=orchestration.chat.state_machine_arn)
        CfnOutput(self, "SweepStateMachineArn", value=orchestration.sweep.state_machine_arn)
        CfnOutput(self, "AuditTable", value=data.audit.table_name)
