#!/usr/bin/env python3
"""Spike: does ChromaDB on EFS keep facts across Lambda cold starts?"""
import aws_cdk as cdk

from stack import EfsChromaSpikeStack

app = cdk.App()

EfsChromaSpikeStack(
    app,
    "SivaCosSpikeEfsChroma",
    # Pinned target: CDK refuses to deploy if your credentials point elsewhere.
    env=cdk.Environment(account="705229834629", region="us-east-1"),
)

cdk.Tags.of(app).add("project", "siva-cos")
cdk.Tags.of(app).add("owner", "sivayerasi")
cdk.Tags.of(app).add("purpose", "spike-efs-chroma")

app.synth()
