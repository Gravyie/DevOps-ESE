#!/usr/bin/env python3
"""AWS architecture diagram with the official AWS icons.

    pip install diagrams && brew install graphviz      # (apt install graphviz on Linux)
    python docs/diagrams/aws_architecture.py           # writes docs/diagrams/05-aws-architecture.png

The Excalidraw diagrams (generate.py) explain the logic. This one shows the AWS services.
"""
from pathlib import Path

from diagrams import Cluster, Diagram, Edge
from diagrams.aws.compute import LambdaFunction
from diagrams.aws.database import DynamodbTable
from diagrams.aws.devtools import CommandLineInterface
from diagrams.aws.general import GenericFirewall, User
from diagrams.aws.integration import Eventbridge, SimpleNotificationServiceSnsEmailNotification, SNS
from diagrams.aws.management import (Cloudformation, CloudformationStack, Cloudtrail, Cloudwatch, CloudwatchAlarm,
                                     Config, SystemsManagerAutomation, SystemsManagerParameterStore)
from diagrams.aws.network import VPC
from diagrams.aws.security import IAMAWSSts, IAMRole
from diagrams.aws.storage import SimpleStorageServiceS3Bucket
from diagrams.onprem.ci import GithubActions
from diagrams.onprem.vcs import Github

OUT = Path(__file__).with_name("05-aws-architecture")

ORANGE, RED, GREY, GREEN, BLUE = "#E8590C", "#C92A2A", "#868E96", "#2B8A3E", "#1C7ED6"
graph = {"fontname": "Helvetica", "fontsize": "26", "labelloc": "t", "pad": "0.6", "nodesep": "0.55",
         "ranksep": "1.0", "splines": "spline", "bgcolor": "white"}
node = {"fontname": "Helvetica", "fontsize": "12.5"}
edge = {"fontname": "Helvetica", "fontsize": "11.5", "color": "#495057"}


def cluster(label, color="#F8F9FA", border="#CED4DA"):
    return Cluster(label, graph_attr={"bgcolor": color, "pencolor": border, "fontname": "Helvetica-Bold",
                                      "fontsize": "15", "margin": "18", "style": "rounded"})


with Diagram("Plumb on AWS: notice a hand-made change, compare with Git, fix it, check it", filename=str(OUT),
             show=False, direction="LR", outformat="png", graph_attr=graph, node_attr=node, edge_attr=edge):

    with cluster("Source of truth & delivery", "#F3F0FF", "#B197FC"):
        repo = Github("Git repo\n(templates + rules)")
        actions = GithubActions("GitHub Actions\nCI: tests, lint, cfn-guard\nCD: approval + deploy")
    with cluster("People", "#FFF5F5", "#FFA8A8"):
        engineer = User("Engineer\n(AWS console / CLI)\n= the drift")
        laptop = CommandLineInterface("plumb CLI + web view\n(your laptop)")

    with cluster("AWS account (ap-south-1)", "#FFFFFF", "#232F3E"):
        sts = IAMAWSSts("IAM OIDC\n(short-lived creds)")

        with cluster("Watched stacks  (tag plumb:governed=true)", "#E7F5FF", "#74C0FC"):
            cfn = Cloudformation("CloudFormation\ndrift detection")
            stack = CloudformationStack("stack:\npayments-api")
            with cluster("its resources", "#FFFFFF", "#A5D8FF"):
                sg = GenericFirewall("Security group")
                bucket = SimpleStorageServiceS3Bucket("S3 bucket")
                param = SystemsManagerParameterStore("SSM parameter")
                vpc = VPC("VPC")

        with cluster("Notice", "#FFF4E6", "#FFC078"):
            trail = Cloudtrail("CloudTrail\n(every API call)")
            config = Config("AWS Config\n4 safety rules")
            bus = Eventbridge("EventBridge\nAPI-call rule · compliance\nrule · 6-hour full check")

        with cluster("Plumb engine (Python, boto3)", "#EBFBEE", "#8CE99A"):
            drift = LambdaFunction("Lambda\ndrift responder")
            comp = LambdaFunction("Lambda\ncompliance responder")
            runbook = SystemsManagerAutomation("SSM Automation\n(AWS runbooks)")
            mode = SystemsManagerParameterStore("/plumb/mode\n(auto-fix switch)")
            roles = IAMRole("IAM roles\n(writes only on\ntagged resources)")

        clickops = GenericFirewall("Hand-made SG\n(in no stack)")

        with cluster("Record · alert · observe", "#F8F9FA", "#CED4DA"):
            ledger = DynamodbTable("DynamoDB\nincidents · locks\nexemptions")
            sns = SNS("SNS topic")
            cw = Cloudwatch("CloudWatch\nmetrics + dashboard")
            alarm = CloudwatchAlarm("3 alarms")
            logs = SimpleStorageServiceS3Bucket("S3\nCloudTrail + Config\nlogs (7 days)")

    email = SimpleNotificationServiceSnsEmailNotification("Email\nalert")

    # the legitimate path
    repo >> Edge(label="PR merged") >> actions
    actions >> Edge(label="OIDC") >> sts >> Edge(label="change set\n(after approval)", color=BLUE) >> stack
    stack >> Edge(label="compared by", style="dotted", color=GREY) >> cfn
    stack - Edge(style="dashed", color=GREY) - [sg, bucket, param, vpc]

    # the drift
    engineer >> Edge(label="changes by hand", color=RED, penwidth="2") >> sg
    engineer >> Edge(color=RED, style="dashed") >> clickops

    # notice
    [sg, bucket, param] >> Edge(label="API calls", color=GREY, style="dashed") >> trail
    trail >> Edge(color=GREY, style="dotted") >> logs
    clickops >> Edge(label="evaluated", color=GREY, style="dashed") >> config
    trail >> bus
    config >> Edge(label="NON_COMPLIANT") >> bus
    bus >> Edge(label="in seconds", color=ORANGE, penwidth="2") >> drift
    bus >> Edge(color=ORANGE) >> comp

    # decide, fix, check
    mode >> Edge(label="read every 30s", style="dotted", color=GREY) >> drift
    drift >> Edge(label="1 compare  ·  3 check again", constraint="false", color=BLUE) >> cfn
    drift >> Edge(label="2 smallest fix", constraint="false", color=GREEN, penwidth="2") >> sg
    roles - Edge(constraint="false", style="dotted", color=GREY) - drift
    comp >> Edge(label="stack resources:\nleave to drift responder", constraint="false", style="dashed", color=GREY) >> drift
    comp >> Edge(label="else start runbook") >> runbook >> Edge(label="closes port", constraint="false", color=GREEN) >> clickops

    # record
    drift >> Edge(label="timeline", color=GREY) >> ledger
    drift >> Edge(label="metrics", color=GREY) >> cw >> alarm >> sns
    drift >> Edge(label="alert", color=GREY) >> sns >> email

    # operate
    laptop >> Edge(label="undo · keep · check\n(invoke)", constraint="false", color=ORANGE) >> drift

print(f"wrote {OUT.name}.png")
