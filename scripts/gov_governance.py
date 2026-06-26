# -*- coding: utf-8 -*-
"""gov Governance Plane 데모 (Phase 2) — G2 Ownership + G3 Evaluation 게이트.

검증 게이트(Task 2.0) 결과: AgentCore는 Registry 승인과 Evaluation을 각각 제공하나
**자동으로 묶지 않는다**. owner/team 1급 필드도 없다(description 자유텍스트만).
→ "owner 있고 Evaluation PASS여야만 APPROVED"라는 거버넌스 정책은 **이 게이트
스크립트가 직접 강제**한다. (빌딩블록은 AWS, 정책 연결은 우리 몫 — Phase 3
consultation-only와 같은 패턴.)

구현:
  G2 Ownership — record description에 JSON 규약 `{"owner":{"team":...}}`을 박는다.
                 게이트가 owner team 없으면 승인 거부.
  G3 Evaluation — 승인 전 Evaluation 결과(PASS/FAIL)를 확인. PASS 아니면 승인 거부.
                  **Phase 6.2에서 실호출로 교체 완료** — gov_evaluation.evaluate_boundary()가
                  AgentCore Evaluate(Builtin evaluator + 색인된 span)로 per-runtime 실 채점.
                  더 이상 mock 아님. (게이트 로직은 그대로 — 입력만 mock→실결과.)

데모 시나리오 (3 record):
  1) owner 없음              → 게이트 REJECT (G2 위반)
  2) owner 有 + 평가 미수행 경계 → 게이트 REJECT (G3 위반: 관측·평가 안 된 agent 승인 불가)
  3) owner 有 + Eval 실 PASS  → 게이트 APPROVE  ✅

하드코딩 ID 없음 — CFN describe-stacks에서 registryId 조회.
"""

from __future__ import annotations

import json
import sys
import time

import boto3
from botocore.exceptions import ClientError

import gov_evaluation  # P6.2 실 Evaluation (mock 대체)
import gov_sync  # P8 승인↔런타임 동기화 (C0)

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
cf = boto3.client("cloudformation", region_name=REGION)


def registry_id() -> str:
    outs = cf.describe_stacks(StackName="GovRegistryStack")["Stacks"][0].get("Outputs", [])
    rid = next((o["OutputValue"] for o in outs if o["OutputKey"] == "GovRegistryId"), None)
    if not rid:
        raise SystemExit("!! GovRegistryStack의 GovRegistryId output 없음")
    return rid


def wait_registry_ready(rid: str) -> None:
    for _ in range(20):
        if ctrl.get_registry(registryId=rid).get("status") == "READY":
            return
        time.sleep(6)


# ---- G2: owner 메타데이터 규약 (메타 이원화 — AWS Registry Deep Dive 기준) ----------
# description은 검색·발견용 자연어 본문 + [governance] 마커 뒤 JSON으로 합성한다
# (MCP server schema가 임의 키를 거부 + record에 tags 필드 없음 → 메타는 description뿐).
# 합성/파싱 헬퍼는 gov_sync에 정의(compose_description/parse_governance)해 공유한다.
def governance_block(team: str | None) -> dict:
    """description [governance] 메타에 넣을 거버넌스 블록."""
    meta = {"governed_by": "gov-governance-gate"}
    if team:
        meta["owner"] = {"team": team}
    return meta


def read_owner(rid: str, recid: str) -> dict | None:
    """description의 [governance] 메타에서 owner를 읽는다(구 전체-JSON 폴백 포함)."""
    desc = ctrl.get_registry_record(registryId=rid, recordId=recid).get("description", "") or ""
    return gov_sync.parse_governance(desc).get("owner")


# ---- G3: Evaluation 결과 (Phase 6.2 실호출 — gov_evaluation 위임) -----------------
def evaluation_verdict(boundary: str, evaluable: bool = True) -> tuple[str, dict]:
    """경계 harness의 실 Evaluation verdict("PASS"/"FAIL") + 상세 반환.

    Phase 6.2에서 mock→실호출 교체 완료. AgentCore Evaluate(Builtin evaluator +
    색인된 ADOT span)로 per-runtime 채점한다(gov_evaluation.evaluate_boundary).
    게이트 로직(approve_gate)은 불변 — 입력만 실화("그릇은 진짜, 내용물만 실화").

    evaluable=True 경계는 표준 평가 질문으로 세션을 만들어 채점한다(재현성). evaluable=False
    경계는 표준 세션을 만들지 않으므로 평가 미수행 → 자연히 FAIL
    → "관측·평가 안 된 agent는 승인 불가"라는 거버넌스 메시지가 된다(G3 case).
    """
    try:
        return gov_evaluation.evaluate_boundary(boundary, create_if_missing=evaluable)
    except SystemExit as e:  # 세션/로그그룹 없음 → 평가 미수행 = FAIL
        return "FAIL", {"reason": str(e), "reasons": ["평가 미수행 (세션/로그그룹 없음)"]}


def make_record(rid: str, name: str, team: str | None) -> str:
    # 메타 이원화: description=자연어(검색용) + [governance] 마커 뒤 owner JSON.
    server_inline = json.dumps({"name": f"io.gov/{name}",
        "description": f"Governance demo MCP record '{name}' for the G2/G3 approval gate.",
        "version": "1.0.0"})
    tools_inline = json.dumps({"tools": [
        {"name": "noop", "description": "Placeholder tool for governance-gate demonstration.",
         "inputSchema": {"type": "object", "properties": {"q": {"type": "string"}}, "required": []}}]})
    nl = (f"Governance approval-gate demo record '{name}'. Validates owner (G2) and "
          f"Evaluation PASS (G3) before approval. Keywords: governance, approval, ownership, evaluation gate.")
    resp = ctrl.create_registry_record(
        registryId=rid, name=name,
        description=gov_sync.compose_description(nl, governance_block(team)),
        descriptorType="MCP", recordVersion="1.0",
        descriptors={"mcp": {
            "server": {"schemaVersion": "2025-12-11", "inlineContent": server_inline},
            "tools": {"protocolVersion": "2024-11-05", "inlineContent": tools_inline}}})
    recid = resp["recordArn"].split("/")[-1]
    for _ in range(12):
        if ctrl.get_registry_record(registryId=rid, recordId=recid).get("status") in ("DRAFT", "CREATE_FAILED"):
            break
        time.sleep(3)
    return recid


def reject(rid: str, recid: str, reason: str) -> None:
    """게이트 거부 시 record를 REJECTED로 마킹 + statusReason에 사유 기록.

    AWS Registry 상태머신(approval flow): DRAFT→PENDING_APPROVAL→REJECTED.
    DRAFT 방치가 아니라 REJECTED로 전이해야 Publisher에게 "거부됨 + 사유" 피드백이
    가고, 감사 추적이 남으며, REJECTED는 discovery 검색에서 자동 제외된다.
    """
    try:
        if ctrl.get_registry_record(registryId=rid, recordId=recid).get("status") == "DRAFT":
            ctrl.submit_registry_record_for_approval(registryId=rid, recordId=recid)
            time.sleep(2)
        ctrl.update_registry_record_status(
            registryId=rid, recordId=recid, status="REJECTED", statusReason=reason)
        time.sleep(2)
    except ClientError as e:
        print(f"   (REJECTED 마킹 실패: {e.response['Error']['Code']})")


def approve_gate(rid: str, recid: str, boundary: str, evaluable: bool = True) -> tuple[bool, str]:
    """★ 거버넌스 게이트: owner 有(G2) AND Evaluation PASS(G3)일 때만 APPROVED.

    네이티브엔 이 연결이 없으므로 여기서 강제한다.
    G3는 boundary harness의 실 Evaluation(gov_evaluation) 결과를 확인한다.
    evaluable=False면 표준 평가 세션을 만들지 않아 평가 미수행 → FAIL(G3 데모 case).
    거부 시 record를 REJECTED로 마킹(사유 포함) — DRAFT 방치 아님.
    """
    owner = read_owner(rid, recid)
    if not owner or not owner.get("team"):
        reason = "G2 위반: owner team 없음 — 소유자 없는 agent는 운영 불가 (gov.md §10)"
        reject(rid, recid, reason)
        return False, reason

    verdict, detail = evaluation_verdict(boundary, evaluable=evaluable)
    if verdict != "PASS":
        why = "; ".join(detail.get("reasons", [])) or detail.get("reason", "")
        reason = f"G3 위반: Evaluation={verdict} (경계={boundary}) — PASS만 승인. {why} (gov.md §9)"
        reject(rid, recid, reason)
        return False, reason

    # 둘 다 통과 → 실제 승인 워크플로
    ctrl.submit_registry_record_for_approval(registryId=rid, recordId=recid)
    time.sleep(2)
    ctrl.update_registry_record_status(
        registryId=rid, recordId=recid, status="APPROVED",
        statusReason=f"gate PASS: owner={owner['team']}, evaluation=PASS")
    time.sleep(2)

    # ★ Phase 8: 승인↔런타임 동기화 (C0). APPROVED 이벤트는 EventBridge로 안 나오므로
    #   (8.0 게이트 확인) 여기서 직접 호출 = "owner+Eval PASS → APPROVED → 동기화 → 호출 가능".
    #   tool_binding 메타 없는 record는 skip(동기화 대상 아님).
    sync = gov_sync.sync_record(rid, recid)
    msg = f"APPROVED: owner={owner['team']}, evaluation=PASS"
    if sync.get("synced"):
        msg += (f" → 동기화: target={sync['logical_name']}"
                f"({'생성' if sync['target_created'] else '기존'}), "
                f"Cedar={sync['policies_created'] or '기존'}")
    return True, msg


def main() -> None:
    rid = registry_id()
    print("=" * 72)
    print("gov Governance Plane 데모 (Phase 2) — Ownership(G2) + Evaluation 게이트(G3)")
    print("=" * 72)
    print(f"gov-registry: {rid}")
    wait_registry_ready(rid)

    # boundary = G3 실 평가 대상. evaluable = 평가 인프라(표준 세션) 부여 여부.
    #   financial(evaluable=True)  : 표준 평가 질문으로 세션 생성→채점 → 실 PASS.
    #   newcomer(평가기록 없음)     : 아직 한 번도 관측·평가된 적 없는 '신규 등록 agent'.
    #     실제 harness/로그그룹이 없어 평가 자체가 불가 → 평가 미수행 → FAIL.
    #     ★ 특정 경계(engineering)에 묶지 않는다 — engineering이 Lab6 등으로 평가되면
    #       시나리오가 깨졌었다. '평가기록이 원천적으로 없는 신규 agent'로 못박아 항상 재현.
    cases = [
        ("gov-eval-noowner", None, "newcomer", False, "owner 없음 → REJECT 기대 (G2)"),
        ("gov-eval-faileval", "Platform Team", "newcomer", False, "owner 有 + 평가기록 없는 신규 agent → REJECT 기대 (G3)"),
        ("gov-eval-approved", "Finance Team", "financial", True, "owner 有 + Eval 실 PASS → APPROVE 기대"),
    ]

    # make_record는 멱등 아님 → 재실행 시 동명 record 누적 방지로 기존 데모 record 정리.
    # (REJECTED/APPROVED가 쌓이면 카탈로그 오염 — 데모는 깨끗한 상태에서 시작.)
    demo_names = {c[0] for c in cases}
    for r in ctrl.list_registry_records(registryId=rid).get("registryRecords", []):
        if r.get("name") in demo_names:
            try:
                ctrl.delete_registry_record(registryId=rid, recordId=r["recordArn"].split("/")[-1])
                time.sleep(1)
            except ClientError:
                pass
    for name, team, boundary, evaluable, expect in cases:
        print(f"\n--- {name} ({expect}) ---")
        try:
            recid = make_record(rid, name, team)
        except ClientError as e:
            print(f"   record 생성 실패: {e.response['Error']['Code']} {e.response['Error']['Message'][:120]}")
            continue
        ok, reason = approve_gate(rid, recid, boundary, evaluable=evaluable)
        final = ctrl.get_registry_record(registryId=rid, recordId=recid).get("status")
        mark = "✅ APPROVED" if ok else "⛔ 게이트 거부"
        print(f"   {mark}: {reason}")
        print(f"   record status = {final}")

    print("\n핵심: AgentCore는 승인·Evaluation 빌딩블록을 주지만 둘을 자동으로 묶지 않는다.")
    print("      'owner 有 + Eval PASS여야 APPROVED'는 이 게이트가 강제한다 (gov.md §9·§10).")


if __name__ == "__main__":
    main()
