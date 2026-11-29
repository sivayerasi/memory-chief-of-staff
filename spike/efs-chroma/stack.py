from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecr_assets as ecr_assets
from aws_cdk import aws_efs as efs
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct


class EfsChromaSpikeStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        # Private network with NO NAT Gateway and no internet access (free).
        vpc = ec2.Vpc(
            self,
            "Vpc",
            vpc_name="siva-cos-spike",
            max_azs=2,
            nat_gateways=0,
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="isolated",
                    subnet_type=ec2.SubnetType.PRIVATE_ISOLATED,
                    cidr_mask=24,
                )
            ],
        )

        # Shared disk that survives Lambda restarts. Deleted with the stack.
        file_system = efs.FileSystem(
            self,
            "ChromaFs",
            file_system_name="siva-cos-spike-chroma",
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED),
            encrypted=True,
            removal_policy=RemovalPolicy.DESTROY,
        )
        access_point = file_system.add_access_point(
            "ChromaAp",
            path="/chroma",
            create_acl=efs.Acl(owner_uid="1000", owner_gid="1000", permissions="750"),
            posix_user=efs.PosixUser(uid="1000", gid="1000"),
        )

        log_group = logs.LogGroup(
            self,
            "MemoryFnLogs",
            log_group_name="/aws/lambda/siva-cos-spike-memory",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )

        # Memory Lambda: container image (ChromaDB is too big for a zip).
        memory_fn = lambda_.DockerImageFunction(
            self,
            "MemoryFn",
            function_name="siva-cos-spike-memory",
            code=lambda_.DockerImageCode.from_image_asset(
                "lambda",
                platform=ecr_assets.Platform.LINUX_ARM64,
            ),
            architecture=lambda_.Architecture.ARM_64,
            memory_size=2048,
            timeout=Duration.seconds(60),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED),
            filesystem=lambda_.FileSystem.from_efs_access_point(access_point, "/mnt/chroma"),
            environment={
                "CHROMA_PATH": "/mnt/chroma/db",
                "ANONYMIZED_TELEMETRY": "False",
                # The test script changes this value to force a cold start.
                "COLD_START_NONCE": "0",
            },
            log_group=log_group,
        )

        CfnOutput(self, "MemoryFunctionName", value=memory_fn.function_name)
