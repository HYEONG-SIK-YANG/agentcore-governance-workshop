# -*- coding: utf-8 -*-
"""gov 데모 산출물 정리 — 데모 실행 흔적만 삭제, 핵심 자산은 절대 불변.

데모(gov_governance.py / gov_sync.py --demo)를 돌리면 다음 산출물이 남는다:
  · gov-eval-noowner / gov-eval-faileval / gov-eval-approved  (G3 게이트 데모 record)
  · gov-audit-report (동기화 데모 record) + audit-report-mcp Gateway target
    + gov_audit_report_mcp_* Cedar 정책 (동기화/kill switch 잔재)

이 스크립트는 위 데모 흔적만 지운다. ★ 보존(절대 삭제 안 함):
  · 핵심 카탈로그 3 record: gov-shared-mcp / gov-platform-agent / gov-finops-skill
  · 인프라: gateway·harness·policy engine·기존 target(cost-report/org-search)·
    Cedar 정책(gov_cost_*, gov_org_*)·CDK 스택 일체

안전장치: KEEP 화이트리스트 + 데모 prefix 화이트리스트 외에는 손대지 않는다.
하드코딩 ID 없음 — CFN/live 조회.
"""

from __future__ import annotations

import sys
import time

import boto3
from botocore.exceptions import ClientError

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
cf = boto3.client("cloudformation", region_name=REGION)

# ★ 절대 삭제 금지 — 핵심 영속 카탈로그.
KEEP_RECORDS = {"gov-shared-mcp", "gov-platform-agent", "gov-finops-skill"}
# 데모가 만드는 record (이것만 삭제 대상).
DEMO_RECORDS = {"gov-eval-noowner", "gov-eval-faileval", "gov-eval-approved", "gov-audit-report"}
# 동기화 데모가 만드는 Gateway target / Cedar 정책 (이것만 삭제 대상).
DEMO_TARGET = "audit-report-mcp"
DEMO_POLICY_PREFIX = "gov_audit_report_mcp_"   # permit/forbid 둘 다

GATEWAY_NAME = "gov-shared-gateway"
ENGINE_NAME = "gov_shared_gateway_engine"


def registry_id() -> str:
    outs = cf.describe_stacks(StackName="GovRegistryStack")["Stacks"][0].get("Outputs", [])
    return next(o["OutputValue"] for o in outs if o["OutputKey"] == "GovRegistryId")


def clean_records(rid: str) -> None:
    print("[1] 데모 record 삭제 (gov-eval-* / gov-audit-report)")
    for r in ctrl.list_registry_records(registryId=rid).get("registryRecords", []):
        name = r.get("name")
        if name in KEEP_RECORDS:
            print(f"    KEEP {name} ({r.get('status')})")
            continue
        if name in DEMO_RECORDS:
            try:
                ctrl.delete_registry_record(registryId=rid, recordId=r["recordArn"].split("/")[-1])
                print(f"    DELETE {name} ({r.get('status')})")
                time.sleep(1)
            except ClientError as e:
                print(f"    FAIL {name}: {e.response['Error']['Code']}")
        else:
            print(f"    SKIP {name} (데모 대상 아님 — 보존)")


def clean_target() -> None:
    print(f"\n[2] 동기화 데모 Gateway target 삭제 ({DEMO_TARGET})")
    gw = next((g for g in ctrl.list_gateways()["items"] if g["name"] == GATEWAY_NAME), None)
    if not gw:
        print("    gateway 없음 — skip")
        return
    gid = gw["gatewayId"]
    for t in ctrl.list_gateway_targets(gatewayIdentifier=gid).get("items", []):
        if t["name"] == DEMO_TARGET:
            ctrl.delete_gateway_target(gatewayIdentifier=gid, targetId=t["targetId"])
            print(f"    DELETE target {DEMO_TARGET}")
            return
    print(f"    {DEMO_TARGET} 없음 — 이미 정리됨")


def clean_policies() -> None:
    print(f"\n[3] 동기화 데모 Cedar 정책 삭제 ({DEMO_POLICY_PREFIX}*)")
    eng = next((p for p in ctrl.list_policy_engines()["policyEngines"]
                if p["name"] == ENGINE_NAME), None)
    if not eng:
        print("    policy engine 없음 — skip")
        return
    eid = eng.get("policyEngineId") or eng.get("id")
    removed = 0
    for p in ctrl.list_policies(policyEngineId=eid).get("policies", []):
        if p.get("name", "").startswith(DEMO_POLICY_PREFIX):
            ctrl.delete_policy(policyEngineId=eid, policyId=p.get("policyId") or p.get("id"))
            print(f"    DELETE policy {p['name']}")
            removed += 1
    if not removed:
        print(f"    {DEMO_POLICY_PREFIX}* 없음 — 이미 정리됨")


def main() -> None:
    print("=" * 72)
    print("gov 데모 산출물 정리 — 데모 흔적만 삭제, 핵심 자산 보존")
    print("=" * 72)
    rid = registry_id()
    print(f"gov-registry: {rid}")
    print(f"★ 보존: {sorted(KEEP_RECORDS)} + 인프라 일체\n")
    clean_records(rid)
    clean_target()
    clean_policies()
    print("\n" + "=" * 72)
    print("정리 완료. 남은 카탈로그:")
    time.sleep(3)
    for r in sorted(ctrl.list_registry_records(registryId=rid).get("registryRecords", []),
                    key=lambda x: x.get("name", "")):
        print(f"  {r.get('name'):22s} | {r.get('status')}")


if __name__ == "__main__":
    main()
