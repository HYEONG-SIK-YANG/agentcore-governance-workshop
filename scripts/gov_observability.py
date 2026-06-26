# -*- coding: utf-8 -*-
"""gov 거버넌스 관측·가시성 (Phase 6.1) — AgentCore Observability 네이티브 활용.

핵심 메시지: **거버넌스 관측은 직접 구축하는 게 아니라 AgentCore가 네이티브로 준다.**
- CloudWatch Transaction Search (ACTIVE) + OTEL → agent별 trace/span 자동
- AWS/Bedrock-AgentCore 메트릭: Allow/DenyDecisions = "통제가 작동한 증거"
- aws/spans 로그그룹: determining_policies/denied 사유

이 스크립트는 그 네이티브 데이터를 "거버넌스 가시성 한 화면"으로 모아 보여준다
(= CISO/플랫폼팀이 묻는 "지금 우리 agent 환경이 통제되고 있나?"에 답).

하드코딩 ID 없음 — gateway/engine을 live 조회.
"""

from __future__ import annotations

import datetime
import sys

import boto3

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
cw = boto3.client("cloudwatch", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)
xray = boto3.client("xray", region_name=REGION)


def gov_ids() -> tuple[str, str, str]:
    """gov Gateway 이름·ARN suffix + PolicyEngine id (live)."""
    gw = next(g for g in ctrl.list_gateways()["items"] if g["name"] == "gov-shared-gateway")
    gw_res = gw["gatewayId"]  # 메트릭 TargetResource dimension = gatewayId
    eng = next(p for p in ctrl.list_policy_engines()["policyEngines"]
               if p["name"] == "gov_shared_gateway_engine")
    eng_id = eng.get("policyEngineId") or eng.get("id")
    # ★ 메트릭 Policy dimension은 suffix 붙은 이름(gov_org_search_permit_all-XXXX)인데
    #   list_policy_summaries는 suffix 없는 이름을 준다. → 메트릭에서 실제 Policy 값을 수집.
    pols: dict[str, str] = {}
    for m in cw.list_metrics(Namespace="AWS/Bedrock-AgentCore", MetricName="AllowDecisions").get("Metrics", []):
        for d in m["Dimensions"]:
            if d["Name"] == "Policy":
                for base in ("gov_org_search_permit_all", "gov_cost_permit_financial"):
                    if d["Value"].startswith(base):
                        pols[base] = d["Value"]
    return gw_res, eng_id, pols


def metric_sum(metric: str, dims: list[tuple[str, str]], hours: int = 24) -> float:
    end = datetime.datetime.now(datetime.UTC)
    r = cw.get_metric_statistics(
        Namespace="AWS/Bedrock-AgentCore", MetricName=metric,
        Dimensions=[{"Name": k, "Value": v} for k, v in dims],
        StartTime=end - datetime.timedelta(hours=hours), EndTime=end,
        Period=hours * 3600, Statistics=["Sum"])
    return sum(p["Sum"] for p in r.get("Datapoints", []))


def main() -> None:
    print("=" * 72)
    print("gov 거버넌스 관측·가시성 — AgentCore Observability (네이티브)")
    print("=" * 72)

    # 1. 관측 인프라 상태
    print("\n[1] 관측 인프라 (네이티브, 구축 0)")
    try:
        ts = xray.get_trace_segment_destination()
        print(f"  CloudWatch Transaction Search: {ts.get('Status')} → {ts.get('Destination')}")
    except Exception as e:
        print(f"  Transaction Search 조회: {type(e).__name__}")
    spans = logs.describe_log_groups(logGroupNamePrefix="aws/spans").get("logGroups", [])
    print(f"  aws/spans 로그그룹: {'있음 ✅' if spans else '없음'}")
    govlg = logs.describe_log_groups(logGroupNamePrefix="/aws/bedrock-agentcore/runtimes").get("logGroups", [])
    gov_agents = [g["logGroupName"].split("/")[-1] for g in govlg if "gov_" in g["logGroupName"]]
    print(f"  gov agent OTEL 로그그룹: {len(gov_agents)}개 (trace/span/토큰/지연 자동)")

    # 2. 거버넌스 결정 가시성 (통제가 작동한 증거)
    gw_res, eng_id, pols = gov_ids()
    print(f"\n[2] 거버넌스 결정 가시성 (최근 24h, Gateway={gw_res})")
    deny = metric_sum("DenyDecisions",
        [("Mode", "ENFORCE"), ("OperationName", "PartiallyAuthorizeActions"),
         ("PolicyEngine", eng_id), ("TargetResource", gw_res),
         ("ToolName", "cost-report-mcp___cost_report")])
    allow_org = metric_sum("AllowDecisions",
        [("OperationName", "AuthorizeAction"),
         ("Policy", pols.get("gov_org_search_permit_all", "")), ("PolicyEngine", eng_id),
         ("TargetResource", gw_res)])
    print(f"  ❌ DENY  cost_report (경계 위반 차단)  = {deny}")
    print(f"  ✅ ALLOW org_search (permit-all)       = {allow_org}")
    print("  → '누가 무슨 tool을 거부/허용당했나'가 메트릭으로 실시간 집계 = 통제 작동 증거(F1)")

    # 3. 거버넌스 자산 인벤토리 (카탈로그)
    print("\n[3] 거버넌스 자산 인벤토리 (gov-registry 카탈로그)")
    cf = boto3.client("cloudformation", region_name=REGION)
    rid = next(o["OutputValue"] for o in cf.describe_stacks(StackName="GovRegistryStack")["Stacks"][0]["Outputs"]
               if o["OutputKey"] == "GovRegistryId")
    recs = ctrl.list_registry_records(registryId=rid).get("registryRecords", [])
    for r in sorted(recs, key=lambda x: x.get("name", "")):
        print(f"  {r.get('name'):22s} | {r.get('descriptorType'):12s} | {r.get('status')}")

    print("\n핵심: 관측·가시성은 AgentCore Observability가 네이티브로 제공.")
    print("      통제(Cedar)·등록(Registry)·결정(메트릭)이 한 화면에 = '통제되고 있음'을 본다.")
    print("      CloudWatch GenAI Observability 콘솔에서 위 데이터를 시각 대시보드로 확인 가능.")


if __name__ == "__main__":
    main()
