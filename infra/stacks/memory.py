"""Long-term fact memory: ChromaDB on EFS behind a single-copy memory Lambda (ADR-001)."""
from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecr_assets as ecr_assets
from aws_cdk import aws_efs as efs
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from constructs import Construct

from .paths import MEMORY_SRC


class Memory(Construct):
    def __init__(self, scope: Construct, construct_id: str) -> None:
        super().__init__(scope, construct_id)

        isolated = ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED)

        # Private network, no NAT Gateway, no internet (free).
        self.vpc = ec2.Vpc(
            self,
            "Vpc",
            vpc_name="siva-cos-vpc",
            max_azs=2,
            nat_gateways=0,
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="isolated", subnet_type=ec2.SubnetType.PRIVATE_ISOLATED, cidr_mask=24
                )
            ],
        )

        file_system = efs.FileSystem(
            self,
            "ChromaFs",
            file_system_name="siva-cos-chroma",
            vpc=self.vpc,
            vpc_subnets=isolated,
            encrypted=True,  # CR-1
            removal_policy=RemovalPolicy.DESTROY,  # CR-6
        )
        access_point = file_system.add_access_point(
            "ChromaAp",
            path="/chroma",
            create_acl=efs.Acl(owner_uid="1000", owner_gid="1000", permissions="750"),
            posix_user=efs.PosixUser(uid="1000", gid="1000"),
        )

        log_group = logs.LogGroup(
            self,
            "Logs",
            log_group_name="/aws/lambda/siva-cos-memory",
            retention=logs.RetentionDays.ONE_WEEK,
            removal_policy=RemovalPolicy.DESTROY,
        )

        self.function = lambda_.DockerImageFunction(
            self,
            "Function",
            function_name="siva-cos-memory",
            code=lambda_.DockerImageCode.from_image_asset(
                str(MEMORY_SRC), platform=ecr_assets.Platform.LINUX_ARM64
            ),
            architecture=lambda_.Architecture.ARM_64,
            memory_size=2048,
            timeout=Duration.seconds(20),
            # Single writer: concurrent ChromaDB writers on EFS deadlock (Explore 002).
            reserved_concurrent_executions=1,
            vpc=self.vpc,
            vpc_subnets=isolated,
            filesystem=lambda_.FileSystem.from_efs_access_point(access_point, "/mnt/chroma"),
            environment={
                "CHROMA_PATH": "/mnt/chroma/db",
                "ANONYMIZED_TELEMETRY": "False",
                "RECALL_MAX": "5",
            },
            log_group=log_group,
        )
