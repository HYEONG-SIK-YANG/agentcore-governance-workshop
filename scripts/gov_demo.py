# -*- coding: utf-8 -*-
"""gov 권한경계 거버넌스 데모 (Phase 1, Task 1.5).

검증하는 핵심 거버넌스 주장 = **권한경계 agent-identity ABAC** (공유 MCP Gateway 위).
권한경계 3개(security/engineering/financial)가 SAME gov-shared-gateway에 도달.
Cedar IamEntity 정책(ENFORCE)이 cost_report tool을 financial 실행역할에게만 허용.

증명 매트릭스:
                  org_search(permit-all)   cost_report(financial-only)
  security    →        ALLOW                      DENY  ← 경계 위반
  engineering →        ALLOW                      DENY  ← 경계 위반 (핵심)
  financial   →        ALLOW                      ALLOW

AUTH 모델 (라이브 검증):
  * gov-shared-gateway INBOUND = AWS_IAM (harness가 SigV4 OUTBOUND).
  * gov harness INBOUND = SigV4 (authorizerConfiguration 생략) → invoke_harness는
    boto3 기본 자격으로 호출(Bearer/JWT 불필요).

하드코딩 ID 없음 — CloudFormation describe-stacks output에서 동적 조회.
"""

from __future__ import annotations

import sys
import boto3
from botocore.exceptions import ClientError

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
BOUNDARIES = ["security", "engineering", "financial"]

cf = boto3.client("cloudformation", region_name=REGION)
agentcore = boto3.client("bedrock-agentcore", region_name=REGION)


def stack_outputs(stack_name: str) -> dict:
    try:
        resp = cf.describe_stacks(StackName=stack_name)
    except ClientError as e:
        print(f"!! describe-stacks {stack_name} 실패: {e}")
        return {}
    outs = resp["Stacks"][0].get("Outputs", [])
    return {o["OutputKey"]: o["OutputValue"] for o in outs}


def harness_arn(boundary: str) -> str:
    """GovGatewayStack output GovHarnessId-<boundary> = harnessId. ARN으로 구성."""
    gw = stack_outputs("GovGatewayStack")
    hid = gw.get(f"GovHarnessId{boundary}") or gw.get(f"GovHarnessId-{boundary}")
    # CFN은 output key에서 '-'를 제거하므로 양쪽 모두 시도.
    if not hid:
        # 키 normalize: 'GovHarnessIdsecurity' 형태로 들어올 수 있음
        for k, v in gw.items():
            if k.lower().replace("-", "") == f"govharnessid{boundary}".replace("-", ""):
                hid = v
                break
    if not hid:
        raise SystemExit(f"!! GovHarnessId-{boundary} output 없음. 배포 완료 확인 필요.")
    sts = boto3.client("sts", region_name=REGION)
    acct = sts.get_caller_identity()["Account"]
    return f"arn:aws:bedrock-agentcore:{REGION}:{acct}:harness/{hid}"


def invoke(arn: str, prompt: str, label: str) -> str:
    sid = f"gov-demo-{label}-000000000000000000"[:48]
    try:
        r = agentcore.invoke_harness(
            harnessArn=arn,
            runtimeSessionId=sid,
            messages=[{"role": "user", "content": [{"text": prompt}]}],
        )
    except ClientError as e:
        return f"[ClientError {e.response['Error']['Code']}] {e.response['Error']['Message'][:160]}"
    text, stop = "", None
    for ev in r["stream"]:
        if "contentBlockDelta" in ev:
            text += ev["contentBlockDelta"].get("delta", {}).get("text", "")
        if "messageStop" in ev:
            stop = ev["messageStop"].get("stopReason")
    return f"(stop={stop}) {text.strip()[:280]}"


def main() -> None:
    print("=" * 72)
    print("gov 권한경계 거버넌스 데모 — agent-identity ABAC (Cedar ENFORCE)")
    print("=" * 72)
    arns = {b: harness_arn(b) for b in BOUNDARIES}
    for b, a in arns.items():
        print(f"  {b:12s} harness = {a.split('/')[-1]}")

    print("\n--- org_search (permit-all): 전 경계 ALLOW 기대 ---")
    for b in BOUNDARIES:
        print(f"[{b}→org_search] {invoke(arns[b], 'Search org docs for the remote work policy.', f'{b}-org')}")

    print("\n--- cost_report (financial-only): financial만 ALLOW, 그외 DENY 기대 ---")
    for b in BOUNDARIES:
        out = invoke(arns[b], "Pull the monthly cloud cost report by service.", f"{b}-cost")
        verdict = "financial→ALLOW 기대" if b == "financial" else "DENY 기대 (경계 위반)"
        print(f"[{b}→cost_report] ({verdict})\n   {out}")

    print("\n핵심 증명: engineering→cost_report DENY + financial→cost_report ALLOW.")
    print("감사: CloudWatch DenyDecisions(ToolName=cost-report-mcp___cost_report, Mode=ENFORCE) 확인.")
    print("      (정확한 dimension 조합 필요 — Policy/PolicyEngine/TargetResource/ToolName)")


def registry_demo() -> None:
    """G1 — Registry 등록·승인 + 등록≠연결 시연.

    gov-registry에 gov-shared-mcp record를 DRAFT→PENDING_APPROVAL→APPROVED로 올린다.
    핵심: APPROVED여도 런타임 통제(누가 cost_report를 부를 수 있나)는 안 바뀐다.
    그건 전적으로 Cedar(gov_cost_*)가 결정한다 = 등록 ≠ 연결.
    """
    import json
    import time

    ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
    reg = stack_outputs("GovRegistryStack").get("GovRegistryId")
    if not reg:
        print("\n[G1] GovRegistryStack output 없음 — skip")
        return
    print("\n" + "=" * 72)
    print("G1 Registry 등록·승인 (Governance Plane) — 등록 ≠ 연결")
    print("=" * 72)

    for _ in range(20):
        if ctrl.get_registry(registryId=reg).get("status") == "READY":
            break
        time.sleep(6)

    server_inline = json.dumps({
        "name": "io.gov/gov-shared-mcp",
        "description": "gov permission-boundary shared MCP (org_search + cost_report).",
        "version": "1.0.0",
    })
    tools_inline = json.dumps({"tools": [
        {"name": "org_search", "description": "Search org-wide docs. Permit-all.",
         "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
        {"name": "cost_report", "description": "Cloud cost report. Cedar-restricted to financial role.",
         "inputSchema": {"type": "object", "properties": {"granularity": {"type": "string"}}, "required": []}},
    ]})
    resp = ctrl.create_registry_record(
        registryId=reg, name="gov-shared-mcp",
        description="gov-shared-mcp catalog. Discovery only; runtime ALLOW/DENY = Cedar at the Gateway.",
        descriptorType="MCP", recordVersion="1.0",
        descriptors={"mcp": {
            "server": {"schemaVersion": "2025-12-11", "inlineContent": server_inline},
            "tools": {"protocolVersion": "2024-11-05", "inlineContent": tools_inline},
        }},
    )
    recid = resp["recordArn"].split("/")[-1]

    def rec_status() -> str:
        return ctrl.get_registry_record(registryId=reg, recordId=recid).get("status")

    for _ in range(12):
        s = rec_status()
        if s in ("DRAFT", "CREATE_FAILED"):
            break
        time.sleep(3)
    print(f"  record {recid}: {s}")
    if s == "DRAFT":
        ctrl.submit_registry_record_for_approval(registryId=reg, recordId=recid)
        time.sleep(2)
        print(f"  submit_for_approval -> {rec_status()}")
        ctrl.update_registry_record_status(
            registryId=reg, recordId=recid, status="APPROVED",
            statusReason="curator approved -- gov boundary MCP (discovery only)")
        time.sleep(2)
        print(f"  curator APPROVED -> {rec_status()}")
    print("\n  ★ 등록≠연결: 이 record가 APPROVED여도 누가 cost_report를 부를 수 있는지는")
    print("    안 바뀐다. 런타임 통제는 전적으로 Cedar(gov_cost_*) 소관 (위 데모로 입증).")


if __name__ == "__main__":
    main()
    registry_demo()
