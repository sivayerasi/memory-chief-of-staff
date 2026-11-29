"""CDK entry point. One stack, one `cdk deploy`."""
import aws_cdk as cdk
from stacks.chief_of_staff_stack import ChiefOfStaffStack

ACCOUNT = "705229834629"
REGION = "us-east-1"

app = cdk.App()

ChiefOfStaffStack(
    app,
    "SivaCosChiefOfStaff",
    # Pinned target: CDK refuses to deploy if credentials point to another account.
    env=cdk.Environment(account=ACCOUNT, region=REGION),
    description="Memory-backed personal chief of staff (Infinitra ADV08)",
)

for key, value in {"project": "siva-cos", "owner": "sivayerasi"}.items():
    cdk.Tags.of(app).add(key, value)

app.synth()
