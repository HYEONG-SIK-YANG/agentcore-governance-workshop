# -*- coding: utf-8 -*-
"""워크샵 완전 정리 — gov-* 리소스 전부 삭제 (보존 화이트리스트 없음).

`cdk destroy --all` 후 CDK가 못 지우는 잔여를 정리한다. AgentCore harness/gateway/
policy-engine은 CDK custom-resource로 만들어지는데, 비동기 프로비저닝·삭제 타이밍 때문에
CDK destroy가 다음 잔재를 남길 수 있다 (이 워크샵 실제 검증에서 확인):
  - **좀비 harness** : DELETE_FAILED로 남아 이름을 점유 → 재배포가 "already exists"로 실패.
  - **gov_platform_agent / gov-user-gateway** : 스크립트(deploy_platform_runtime / D3)로
    만든 비-CDK 리소스 → CDK가 모름.
  - **policy-engine 잔여 정책** : 정책이 남으면 engine 삭제가 ConflictException.
  - **runtime 로그그룹** : 옛 harness의 /aws/bedrock-agentcore/runtimes/* 로그가 남아
    gov_evaluation의 세션 선택을 오염(LogEventMissing).
  - **registry 레코드** : 런타임 등록분(gov_demo/gov_governance/gov_sync가 생성).

순서: 콘솔/CLI에서 `cdk destroy --all` 먼저, 그다음 이 스크립트. 멱등(재실행 안전).
하드코딩 ID 없음 — 전부 live 조회. boto3 최신 SDK 필요(registry/harness API).
"""
from __future__ import annotations

import sys
import time

import boto3
from botocore.exceptions import ClientError

sys.stdout.reconfigure(encoding="utf-8")
REGION = "us-east-1"

cp = boto3.client("bedrock-agentcore-control", region_name=REGION)
logs = boto3.client("logs", region_name=REGION)


def _is_gov(name: str | None) -> bool:
    return bool(name) and ("gov" in str(name).lower())


def delete_registries() -> None:
    """gov registry의 모든 레코드 + registry 자체 삭제."""
    print("[1] Registry 레코드 + registry 삭제")
    try:
        regs = cp.list_registries().get("registries", cp.list_registries().get("items", []))
    except ClientError as e:
        print(f"  registry 조회 스킵: {e.response['Error']['Code']}")
        return
    for reg in regs:
        rid = reg.get("registryId") or reg.get("name")
        # ★ registryId(예: D6GR8bbf7kSRigkD)엔 'gov'가 없다 → name으로 판별해야 한다.
        if not _is_gov(reg.get("name")) and not _is_gov(rid):
            continue
        try:
            recs = cp.list_registry_records(registryId=rid).get("registryRecords", [])
        except ClientError as e:
            print(f"  ! {rid} 레코드 조회: {e.response['Error']['Code']}")
            recs = []
        for r in recs:
            recid = r["recordArn"].split("/")[-1]
            try:
                cp.delete_registry_record(registryId=rid, recordId=recid)
                print(f"  ✗ record {r.get('name')}")
            except ClientError as e:
                print(f"  ! record {r.get('name')}: {e.response['Error']['Code']}")
        time.sleep(2)
        try:
            cp.delete_registry(registryId=rid)
            print(f"  ✗ registry {rid}")
        except ClientError as e:
            print(f"  ! registry {rid}: {e.response['Error']['Code']}")


def delete_runtimes() -> None:
    """gov agent runtime(예: gov_platform_agent) 삭제 — 비-CDK 배포분."""
    print("\n[2] Agent Runtime 삭제 (gov_platform_agent 등 비-CDK)")
    try:
        rts = cp.list_agent_runtimes().get("agentRuntimes", [])
    except ClientError as e:
        print(f"  조회 스킵: {e.response['Error']['Code']}")
        return
    for rt in rts:
        name = rt.get("agentRuntimeName")
        if not _is_gov(name):
            continue
        # harness_*는 harness가 소유한 runtime — delete_agent_runtime로는 못 지운다
        # (ValidationException). harness 삭제([3])가 함께 정리하므로 건너뛴다.
        if str(name).startswith("harness_"):
            continue
        rid = rt.get("agentRuntimeId") or rt.get("agentRuntimeArn", "").split("/")[-1]
        try:
            cp.delete_agent_runtime(agentRuntimeId=rid)
            print(f"  ✗ runtime {name}")
        except ClientError as e:
            print(f"  ! runtime {name}: {e.response['Error']['Code']}")


def delete_harnesses() -> None:
    """좀비 harness 전부 삭제 + 완전 소멸 대기 (이름 회수 보장)."""
    print("\n[3] Harness 삭제 (좀비 포함) + 소멸 대기")
    try:
        hs = cp.list_harnesses().get("harnesses", [])
    except ClientError as e:
        print(f"  조회 스킵: {e.response['Error']['Code']}")
        return
    gov_hs = [h for h in hs if _is_gov(h.get("harnessName"))]
    for h in gov_hs:
        try:
            cp.delete_harness(harnessId=h["harnessId"])
            print(f"  ✗ harness {h.get('harnessName')} ({h.get('status')})")
        except ClientError as e:
            print(f"  ! harness {h.get('harnessName')}: {e.response['Error']['Code']}")
    # 소멸 대기 — DELETE_FAILED는 재시도, 사라질 때까지(최대 ~6분).
    for _ in range(24):
        time.sleep(15)
        try:
            remaining = [h for h in cp.list_harnesses().get("harnesses", []) if _is_gov(h.get("harnessName"))]
        except ClientError:
            break
        if not remaining:
            print("  ✓ harness 0개 — 이름 회수 완료")
            return
        for h in remaining:
            if h.get("status") == "DELETE_FAILED":
                try:
                    cp.delete_harness(harnessId=h["harnessId"])
                except ClientError:
                    pass
    print("  ! 일부 harness가 아직 남음 — 콘솔에서 확인 필요")


def delete_gateways() -> None:
    """gov gateway(공유/유저) + target 삭제."""
    print("\n[4] Gateway + target 삭제")
    try:
        gws = cp.list_gateways().get("items", [])
    except ClientError as e:
        print(f"  조회 스킵: {e.response['Error']['Code']}")
        return
    for gw in gws:
        if not _is_gov(gw.get("name")):
            continue
        gid = gw["gatewayId"]
        for t in cp.list_gateway_targets(gatewayIdentifier=gid).get("items", []):
            try:
                cp.delete_gateway_target(gatewayIdentifier=gid, targetId=t["targetId"])
                print(f"  ✗ target {t.get('name')}")
            except ClientError as e:
                print(f"  ! target {t.get('name')}: {e.response['Error']['Code']}")
        time.sleep(3)
        try:
            cp.delete_gateway(gatewayIdentifier=gid)
            print(f"  ✗ gateway {gw.get('name')}")
        except ClientError as e:
            print(f"  ! gateway {gw.get('name')}: {e.response['Error']['Code']}")


def delete_policy_engines() -> None:
    """gov policy-engine — 정책 먼저 비우고 engine 삭제 (ConflictException 회피)."""
    print("\n[5] PolicyEngine + 정책 삭제")
    try:
        engs = cp.list_policy_engines().get("policyEngines", [])
    except ClientError as e:
        print(f"  조회 스킵: {e.response['Error']['Code']}")
        return
    for e in engs:
        if not _is_gov(e.get("name")):
            continue
        eid = e.get("policyEngineId") or e.get("id")
        for p in cp.list_policies(policyEngineId=eid).get("policies", []):
            try:
                cp.delete_policy(policyEngineId=eid, policyId=p.get("policyId") or p.get("id"))
                print(f"  ✗ policy {p.get('name')}")
            except ClientError as ex:
                print(f"  ! policy {p.get('name')}: {ex.response['Error']['Code']}")
        time.sleep(5)
        try:
            cp.delete_policy_engine(policyEngineId=eid)
            print(f"  ✗ engine {e.get('name')}")
        except ClientError as ex:
            print(f"  ! engine {e.get('name')}: {ex.response['Error']['Code']}")


def delete_log_groups() -> None:
    """gov harness runtime OTEL 로그그룹 삭제 — 옛 세션이 평가 선택을 오염하지 않도록."""
    print("\n[6] gov runtime 로그그룹 삭제")
    try:
        r = logs.describe_log_groups(logGroupNamePrefix="/aws/bedrock-agentcore/runtimes")
    except ClientError as e:
        print(f"  조회 스킵: {e.response['Error']['Code']}")
        return
    removed = 0
    for g in r.get("logGroups", []):
        name = g["logGroupName"]
        if "gov_" not in name:
            continue
        try:
            logs.delete_log_group(logGroupName=name)
            removed += 1
        except ClientError as e:
            print(f"  ! {name}: {e.response['Error']['Code']}")
    print(f"  ✗ 로그그룹 {removed}개 삭제")


def main() -> None:
    print("=" * 72)
    print("워크샵 완전 정리 — 먼저 `cdk destroy --all` 을 실행했는지 확인하세요.")
    print("=" * 72)
    delete_registries()
    delete_runtimes()
    delete_harnesses()
    delete_gateways()
    delete_policy_engines()
    delete_log_groups()
    print("\n" + "=" * 72)
    print("완료. 콘솔(AgentCore/CloudFormation)에서 gov-* 리소스 0건인지 확인하세요.")
    print("(Track 2를 진행했다면 Okta 앱은 Okta 콘솔에서 수동 삭제.)")


if __name__ == "__main__":
    main()
