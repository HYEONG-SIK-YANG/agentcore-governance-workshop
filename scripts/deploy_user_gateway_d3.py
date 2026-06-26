# -*- coding: utf-8 -*-
"""D3 배선 — gov-user-gateway(CUSTOM_JWT)에 user-level Confused Deputy 통제 설치.

gov-shared-gateway(AWS_IAM, IamEntity=agent)와 별개로, gov-user-gateway는
CUSTOM_JWT inbound + OAuthUser principal이다. 여기에:

  1. Lambda resource permission  — gov-user-gateway가 gov-eks-restart 호출 가능하게.
  2. Gateway target `eks-mcp`     — eks_restart tool 노출 (Cedar action eks-mcp___eks_restart).
  3. PolicyEngine (user 전용)      — gov-user-gateway에 ENFORCE로 attach.
  4. OAuthUser Cedar 정책          — principal.getTag("groups")에 gov-engineering 자격 있을 때만 permit.

증명 시나리오:
  - alice(groups=[gov-financial])  → engineering 자격 없음 → DENY (user-level Confused Deputy 차단)
  - bob  (groups=[gov-engineering])→ ALLOW

★ 미검증 사실(이 스크립트가 드러냄):
  - createPolicy가 CUSTOM_JWT Gateway에서 Cedar statement를 어떻게 검증하는지
    (IAM Gateway는 SigV4 probe였음 — JWT는 다를 수 있음).
  - 배열 claim(groups=['gov-engineering'])을 getTag가 어떻게 노출하는지
    (조인된 문자열인지 스트링화 배열인지). `like "*gov-engineering*"`로 둘 다 견딤.
  추측 없이 실제 응답/에러를 기록한다. 재실행 가능(기존 리소스 재사용/갱신).
"""

from __future__ import annotations

import sys
import time

import boto3
from botocore.exceptions import ClientError

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
# ★ 본인의 AWS 계정 ID로 치환하세요
ACCOUNT = "<YOUR_ACCOUNT_ID>"  # 예: "123456789012"
GATEWAY_NAME = "gov-user-gateway"
ENGINE_NAME = "gov_user_gateway_engine"
EKS_LAMBDA = f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:gov-eks-restart"
TARGET_NAME = "eks-mcp"
TOOL_NAME = "eks_restart"
ACTION_ID = f"{TARGET_NAME}___{TOOL_NAME}"  # Cedar action 식별자

ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
lam = boto3.client("lambda", region_name=REGION)


def find_gateway() -> dict:
    for g in ctl.list_gateways().get("items", []):
        if g["name"] == GATEWAY_NAME:
            return ctl.get_gateway(gatewayIdentifier=g["gatewayId"])
    sys.exit(f"❌ {GATEWAY_NAME} 없음 — Phase 4 G4-c로 먼저 생성 필요.")


def step1_lambda_permission(gateway_arn: str) -> None:
    print("\n[1] Lambda resource permission (gov-user-gateway → gov-eks-restart)")
    sid = "govUserGatewayInvokeEks"
    try:
        lam.add_permission(
            FunctionName="gov-eks-restart",
            StatementId=sid,
            Action="lambda:InvokeFunction",
            Principal="bedrock-agentcore.amazonaws.com",
            SourceArn=gateway_arn,
            SourceAccount=ACCOUNT,
        )
        print("  ✅ permission 추가")
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceConflictException":
            print("  ✓ 이미 존재 (재실행)")
        else:
            print(f"  ⚠️ {e.response['Error']['Code']}: {e.response['Error']['Message'][:200]}")


def step2_target(gateway_id: str) -> str:
    print("\n[2] Gateway target eks-mcp")
    # 기존 동명 target 정리
    for t in ctl.list_gateway_targets(gatewayIdentifier=gateway_id).get("items", []):
        if t.get("name") == TARGET_NAME:
            print(f"  기존 target {t['targetId']} 삭제 후 재생성...")
            ctl.delete_gateway_target(gatewayIdentifier=gateway_id, targetId=t["targetId"])
            time.sleep(5)
    tool_schema = {
        "name": TOOL_NAME,
        "description": "Restart an EKS production cluster. Engineering boundary only.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string", "description": "Cluster name (default prod-eks-001)."},
            },
            "required": [],
        },
    }
    r = ctl.create_gateway_target(
        gatewayIdentifier=gateway_id,
        name=TARGET_NAME,
        description="EKS restart (gov-user-gateway target; engineering-only via OAuthUser Cedar).",
        targetConfiguration={
            "mcp": {"lambda": {"lambdaArn": EKS_LAMBDA, "toolSchema": {"inlinePayload": [tool_schema]}}}
        },
        credentialProviderConfigurations=[{"credentialProviderType": "GATEWAY_IAM_ROLE"}],
    )
    tid = r["targetId"]
    print(f"  ✅ target 생성: {tid} (action={ACTION_ID})")
    return tid


def step3_engine() -> str:
    print("\n[3] PolicyEngine (gov-user-gateway 전용)")
    for e in ctl.list_policy_engines().get("items", ctl.list_policy_engines().get("policyEngines", [])):
        if e.get("name") == ENGINE_NAME:
            eid = e.get("policyEngineId", e.get("id"))
            print(f"  ✓ 기존 엔진 재사용: {eid}")
            return eid
    r = ctl.create_policy_engine(
        name=ENGINE_NAME,
        description="gov user-gateway PolicyEngine — OAuthUser ABAC (D3 user-level Confused Deputy).",
    )
    eid = r["policyEngineId"]
    print(f"  ✅ 엔진 생성: {eid}")
    return eid


def step4_attach(gateway_id: str, engine_arn: str) -> None:
    print("\n[4] gov-user-gateway에 엔진 ENFORCE attach")
    g = ctl.get_gateway(gatewayIdentifier=gateway_id)
    try:
        ctl.update_gateway(
            gatewayIdentifier=gateway_id,
            name=g["name"],
            roleArn=g["roleArn"],
            protocolType=g["protocolType"],
            authorizerType=g["authorizerType"],
            authorizerConfiguration=g["authorizerConfiguration"],
            policyEngineConfiguration={"arn": engine_arn, "mode": "ENFORCE"},
        )
        print("  ✅ attach (ENFORCE)")
    except ClientError as e:
        print(f"  ❌ {e.response['Error']['Code']}: {e.response['Error']['Message'][:300]}")
        raise


def step5_policies(engine_id: str, gateway_arn: str) -> None:
    print("\n[5] OAuthUser Cedar 정책")
    resource = f'AgentCore::Gateway::"{gateway_arn}"'
    action = f'AgentCore::Action::"{ACTION_ID}"'
    # ★ 권한경계 claim은 단일 문자열(boundary). 실측 확정: 배열 claim(groups/scp)은
    #   call 인가에서 tag 값 비교가 전부 실패(hasTag만 성공) — list 가시성과 다름.
    #   문서 BP(policy-conditions: getTag("x")=="...")는 문자열 claim 전제. Okta에서
    #   Groups.startsWith("OKTA","gov-",100)[0]로 단일 문자열 boundary를 발급해 해결.
    cond = 'principal.hasTag("boundary") && principal.getTag("boundary") == "gov-engineering"'
    # permit: gov-engineering 자격자만 eks_restart 가능. (default-deny가 나머지 차단)
    permit = (
        "permit(\n"
        "  principal is AgentCore::OAuthUser,\n"
        f"  action == {action},\n"
        f"  resource == {resource}\n"
        ") when {\n"
        f"  {cond}\n"
        "};"
    )
    # forbid(명시적): engineering 자격 없으면 거부 — 감사 span에 결정 정책 노출(권한경계 위반 증거).
    forbid = (
        "forbid(\n"
        "  principal is AgentCore::OAuthUser,\n"
        f"  action == {action},\n"
        f"  resource == {resource}\n"
        ") unless {\n"
        f"  {cond}\n"
        "};"
    )
    targets = [
        ("gov_eks_permit_engineering", "permit eks_restart for gov-engineering boundary users.", permit),
        ("gov_eks_forbid_non_engineering", "forbid eks_restart unless user has gov-engineering.", forbid),
    ]
    target_names = {n for n, _, _ in targets}
    # ★ list_policy_summaries 응답 키는 "policies" (not "items"). 엔진의 D3 정책 +
    #   probe/tmp 잔재를 전부 정리 (재실행 멱등성 + ConflictException 회피).
    try:
        existing = ctl.list_policy_summaries(policyEngineId=engine_id).get("policies", [])
        for p in existing:
            nm = p.get("name", "")
            if nm in target_names or nm.startswith("gov_eks_probe") or nm.startswith("gov_eks_tmp"):
                ctl.delete_policy(policyEngineId=engine_id, policyId=p["policyId"])
                print(f"  기존 {nm} 삭제")
        time.sleep(8)  # createPolicy 유니크 체크 eventual consistency
    except ClientError as e:
        print("  정리 경고:", e.response["Error"]["Code"])

    for name, desc, stmt in targets:
        try:
            r = ctl.create_policy(
                policyEngineId=engine_id,
                name=name,
                description=desc,
                definition={"cedar": {"statement": stmt}},
                validationMode="IGNORE_ALL_FINDINGS",
            )
            print(f"  ✅ {name}: {r['policyId']}")
        except ClientError as e:
            print(f"  ❌ {name} — {e.response['Error']['Code']}: {e.response['Error']['Message'][:400]}")
            print("     → CUSTOM_JWT Gateway에서 createPolicy 검증이 IAM과 다를 수 있음. 메시지로 판단.")


def main() -> None:
    print("=" * 72)
    print("D3 배선 — gov-user-gateway user-level Confused Deputy 통제")
    print("=" * 72)
    g = find_gateway()
    gid = g["gatewayId"]
    garn = g["gatewayArn"]
    print(f"  gateway: {gid}  ({g['authorizerType']})")

    step1_lambda_permission(garn)
    step2_target(gid)
    eid = step3_engine()
    earn = f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:policy-engine/{eid}"
    # 엔진 ARN 정확형 확인
    try:
        es = ctl.get_policy_engine(policyEngineId=eid)
        earn = es.get("policyEngineArn", earn)
    except ClientError:
        pass
    print(f"  engine ARN: {earn}")
    step4_attach(gid, earn)
    step5_policies(eid, garn)

    print("\n" + "=" * 72)
    print("완료. 검증: scripts/verify/v4_d3_e2e.py (alice DENY / bob ALLOW)")
    print("=" * 72)


if __name__ == "__main__":
    main()
