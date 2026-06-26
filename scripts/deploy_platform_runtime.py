# -*- coding: utf-8 -*-
"""gov_platform_agent Runtime 배포 (Direct code deployment, Docker 불필요).

Phase 3 Task 3.2. Windows에서 Docker 없이 AgentCore Runtime에 Strands agent 배포:
  1. arm64 wheel 패키징 (uv --python-platform aarch64-manylinux2014)
  2. deployment_package.zip + main.py
  3. S3 업로드 (GovControlStack 버킷)
  4. CreateAgentRuntime(codeConfiguration.code.s3, runtime=PYTHON_3_13, entryPoint=[main.py])
     - roleArn = gov-platform-role (InvokeHarness only = consultation-only)
     - 환경변수로 경계 harness ARN 3개 주입 (consult_boundary가 사용)

재실행 가능: 동명 Runtime 있으면 UpdateAgentRuntime, 없으면 Create.
경계 harness ARN은 GovGatewayStack output(GovHarnessId-*)에서 동적 조회.
"""

from __future__ import annotations

import os
import subprocess
import sys
import zipfile
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
RUNTIME_NAME = "gov_platform_agent"
MODEL_ID = "us.anthropic.claude-haiku-4-5-20251001-v1:0"

ROOT = Path(__file__).resolve().parent.parent
AGENT_DIR = ROOT / "agents" / "platform-agent"
PKG_DIR = AGENT_DIR / "deployment_package"
ZIP_PATH = AGENT_DIR / "deployment_package.zip"

cf = boto3.client("cloudformation", region_name=REGION)
s3 = boto3.client("s3", region_name=REGION)
ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
sts = boto3.client("sts", region_name=REGION)
ACCOUNT = sts.get_caller_identity()["Account"]


def stack_outputs(name: str) -> dict:
    outs = cf.describe_stacks(StackName=name)["Stacks"][0].get("Outputs", [])
    return {o["OutputKey"]: o["OutputValue"] for o in outs}


def boundary_harness_arns() -> dict:
    gw = stack_outputs("GovGatewayStack")
    arns = {}
    for b in ("security", "engineering", "financial"):
        hid = next((v for k, v in gw.items()
                    if k.lower().replace("-", "") == f"govharnessid{b}"), None)
        if hid:
            arns[b] = f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:harness/{hid}"
    return arns


def build_zip() -> None:
    print("1) arm64 wheel 패키징 (uv)...")
    if PKG_DIR.exists():
        import shutil
        shutil.rmtree(PKG_DIR)
    subprocess.run([
        "uv", "pip", "install",
        "--python-platform", "aarch64-manylinux2014",
        "--python-version", "3.13",
        "--target", str(PKG_DIR),
        "--only-binary=:all:",
        "bedrock-agentcore", "strands-agents",
    ], check=True, cwd=str(AGENT_DIR))

    print("2) deployment_package.zip 생성 (의존성 + main.py)...")
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in PKG_DIR.rglob("*"):
            if p.is_file():
                zf.write(p, p.relative_to(PKG_DIR))
        zf.write(AGENT_DIR / "main.py", "main.py")
    size_mb = ZIP_PATH.stat().st_size / 1024 / 1024
    print(f"   zip 크기: {size_mb:.1f} MB (한도 250MB)")


def upload_zip(bucket: str) -> str:
    prefix = f"{RUNTIME_NAME}/deployment_package.zip"
    print(f"3) S3 업로드 → s3://{bucket}/{prefix}")
    s3.upload_file(str(ZIP_PATH), bucket, prefix,
                   ExtraArgs={"ExpectedBucketOwner": ACCOUNT})
    return prefix


def create_or_update_runtime(bucket: str, prefix: str, role_arn: str, arns: dict) -> None:
    env = {
        "BEDROCK_MODEL_ID": MODEL_ID,
        "GOV_SECURITY_HARNESS_ARN": arns.get("security", ""),
        "GOV_ENGINEERING_HARNESS_ARN": arns.get("engineering", ""),
        "GOV_FINANCIAL_HARNESS_ARN": arns.get("financial", ""),
    }
    artifact = {
        "codeConfiguration": {
            "code": {"s3": {"bucket": bucket, "prefix": prefix}},
            "runtime": "PYTHON_3_13",
            "entryPoint": ["main.py"],
        }
    }
    # 기존 Runtime 있나?
    existing = None
    for rt in ctrl.list_agent_runtimes().get("agentRuntimes", []):
        if rt.get("agentRuntimeName") == RUNTIME_NAME:
            existing = rt.get("agentRuntimeId") or rt.get("agentRuntimeArn", "").split("/")[-1]
            break

    if existing:
        print(f"4) UpdateAgentRuntime (기존 {existing})...")
        r = ctrl.update_agent_runtime(
            agentRuntimeId=existing,
            agentRuntimeArtifact=artifact,
            roleArn=role_arn,
            networkConfiguration={"networkMode": "PUBLIC"},
            environmentVariables=env,
        )
    else:
        print("4) CreateAgentRuntime...")
        r = ctrl.create_agent_runtime(
            agentRuntimeName=RUNTIME_NAME,
            agentRuntimeArtifact=artifact,
            roleArn=role_arn,
            networkConfiguration={"networkMode": "PUBLIC"},
            environmentVariables=env,
        )
    print("   agentRuntimeArn:", r.get("agentRuntimeArn"))
    print("   status:", r.get("status"))
    print("\n경계 harness 주입:", {k: v.split('/')[-1] for k, v in arns.items()})


def main() -> None:
    print("=" * 72)
    print("gov_platform_agent Runtime 배포 (Direct code deployment, Docker 불필요)")
    print("=" * 72)
    ctrl_out = stack_outputs("GovControlStack")
    bucket = ctrl_out.get("GovPlatformDeployBucket") or f"gov-platform-code-{ACCOUNT}-{REGION}"
    role_arn = ctrl_out["GovPlatformRoleArn"]
    arns = boundary_harness_arns()
    if len(arns) < 3:
        print(f"!! 경계 harness ARN 부족: {arns}")
        sys.exit(1)
    build_zip()
    prefix = upload_zip(bucket)
    create_or_update_runtime(bucket, prefix, role_arn, arns)
    print("\n다음: scripts/gov_orchestration.py로 오케스트레이션 데모.")


if __name__ == "__main__":
    main()
