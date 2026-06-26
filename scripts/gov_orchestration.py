# -*- coding: utf-8 -*-
"""gov Control Plane 오케스트레이션 데모 (Phase 3, Task 3.3).

gov.md §5·§6 살아있는 실연:
  User → gov_platform_agent(Runtime) → intent 분석 → 권한경계 선택
       → consult_boundary(InvokeHarness)로 경계 harness에 정보 요청 → 통합 응답.

핵심 증명:
  1. 멀티경계 오케스트레이션: "왜 EKS 비용이 늘었어?" → financial(비용) + engineering
     (노드) 양쪽 consultation → 통합 (gov.md §5).
  2. A2A consultation-only (§6): Platform 실행역할은 InvokeHarness만 보유,
     CallTool/InvokeGateway 권한 0. → Platform은 경계 agent에 "물어볼" 수만 있고
     cost_report 같은 tool을 직접 실행하거나 권한을 행사시킬 수 없다.
     (gov-platform-policy IAM으로 강제 — 아래에서 확인 출력.)

하드코딩 ID 없음 — list_agent_runtimes / IAM에서 동적 조회.
"""

from __future__ import annotations

import json
import sys

import boto3
from botocore.exceptions import ClientError

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
RUNTIME_NAME = "gov_platform_agent"

ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
data = boto3.client("bedrock-agentcore", region_name=REGION)
iam = boto3.client("iam", region_name=REGION)


def platform_runtime_arn() -> str:
    for rt in ctrl.list_agent_runtimes().get("agentRuntimes", []):
        if rt.get("agentRuntimeName") == RUNTIME_NAME:
            return rt["agentRuntimeArn"]
    raise SystemExit("!! gov_platform_agent Runtime 없음 — deploy_platform_runtime.py 먼저")


def invoke_platform(arn: str, prompt: str, label: str) -> str:
    payload = json.dumps({"prompt": prompt}).encode("utf-8")
    sid = (f"gov-orch-{label}-" + "0" * 40)[:48]  # >= 33자 보장
    try:
        r = data.invoke_agent_runtime(
            agentRuntimeArn=arn,
            runtimeSessionId=sid,
            contentType="application/json",
            accept="application/json",
            payload=payload,
        )
    except ClientError as e:
        return f"[ClientError {e.response['Error']['Code']}] {e.response['Error']['Message'][:200]}"
    body = r.get("response")
    if hasattr(body, "read"):
        body = body.read()
    if isinstance(body, (bytes, bytearray)):
        body = body.decode("utf-8", "replace")
    body = str(body)
    # 응답은 `data: "<조각>"` SSE 라인들. 조각을 합쳐 최종 텍스트만 복원.
    parts = []
    for line in body.splitlines():
        line = line.strip()
        if line.startswith('data: "') and line.endswith('"'):
            try:
                parts.append(json.loads(line[len("data: "):]))
            except ValueError:
                pass
    text = "".join(parts).strip()
    return text[:1500] if text else body[:1500]


def show_consultation_only_iam() -> None:
    """gov-platform-policy를 읽어 InvokeHarness만 있고 CallTool/Gateway는 없음을 증명."""
    print("\n" + "=" * 72)
    print("A2A consultation-only 강제 (IAM scope) — gov.md §6")
    print("=" * 72)
    try:
        pol = iam.get_role_policy(RoleName="gov-platform-role", PolicyName="gov-platform-policy")
        doc = pol["PolicyDocument"]
    except ClientError as e:
        print("  정책 조회 실패:", e.response["Error"]["Code"])
        return
    actions = []
    for st in doc.get("Statement", []):
        acts = st.get("Action", [])
        actions.extend(acts if isinstance(acts, list) else [acts])
    bac = [a for a in actions if a.startswith("bedrock-agentcore:")]
    print("  Platform 실행역할의 bedrock-agentcore 액션:", bac)
    has_invoke = any("InvokeHarness" in a for a in bac)
    has_tool = any(("CallTool" in a or "InvokeGateway" in a) for a in bac)
    print(f"  → InvokeHarness(consultation) 보유: {has_invoke}")
    print(f"  → CallTool/InvokeGateway(권한위임) 보유: {has_tool}")
    if has_invoke and not has_tool:
        print("  ✅ consultation-only 성립: 경계 agent에 '물어볼' 수만 있고, tool 직접 실행·권한 위임 불가.")
    else:
        print("  ⚠️ 정책 점검 필요.")


def main() -> None:
    arn = platform_runtime_arn()
    print("=" * 72)
    print("gov Control Plane 오케스트레이션 데모 (Phase 3) — gov.md §5·§6")
    print("=" * 72)
    print(f"gov_platform_agent: {arn.split('/')[-1]}")

    # 1) 단일 경계 intent (콘솔 인코딩 이슈 회피 위해 프롬프트는 영어)
    print("\n--- [Q1] single boundary: monthly cloud cost (expect financial) ---")
    print(invoke_platform(arn, "What is this month's cloud cost by service?", "q1"))

    # 2) 멀티 경계 오케스트레이션 (gov.md §5 핵심 그림)
    print("\n--- [Q2] multi-boundary: why did EKS cost rise? (expect financial+engineering) ---")
    print(invoke_platform(arn, "Why did our EKS cost go up? Analyse the cost data together with recent infrastructure changes.", "q2"))

    # 3) consultation-only IAM 증명
    show_consultation_only_iam()

    print("\n핵심: Platform은 tool을 직접 안 쓰고 경계 harness에 consultation만 한다(§6).")
    print("      멀티경계 질문도 각 경계에 물어 통합한다(§5). = 3평면 Control 살아있음.")


if __name__ == "__main__":
    main()
