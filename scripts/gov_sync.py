# -*- coding: utf-8 -*-
"""gov 승인↔런타임 동기화 + kill switch (Phase 8, C0·E1) — 거버넌스 최대 공백 해법.

검증 게이트(8.0) 결과:
  · Registry는 EventBridge로 **"Pending Approval" 전이만** 발행한다(APPROVED는 발행 안 함).
    source=aws.bedrock-agentcore, detail-type="Registry Record State changed to Pending Approval".
    → APPROVED→런타임 연결은 네이티브 이벤트로 자동화 불가 → **승인 워크플로가 직접 동기화 호출**.
    → EventBridge는 "승인 대기 통지"(Phase 9 감지)에만 활용.

핵심 통찰(DECK "AWS가 비워둔 유일한 칸"):
  Registry 승인 = "검색 가능"일 뿐. harness가 실제로 호출하려면 Gateway target + Cedar permit이
  있어야 한다. 이 동기화는 AWS 네이티브가 아니라 우리가 메운다.
    APPROVED  record → Gateway target 생성 + Cedar permit(+scoped forbid) 추가  (sync_record)
    DEPRECATED record → Gateway target 삭제 + permit 제거 (forbid 유지=차단)     (kill_switch)
  → "owner + Eval PASS여야 APPROVED, APPROVED여야 동기화, 동기화돼야 호출 가능" 라이프사이클 완성.

설계 원칙(이 repo 표준):
  · 하드코딩 ID 없음 — gateway/engine/account/role/lambda 전부 live 조회.
  · tool 연결 명세(toolSchema·scoping)는 **record description 메타**에서 읽는다(tool별 분기 0, 범용).
  · 멱등 — 이미 연결된 record 재동기화 무해(존재하면 skip).

record description 메타 규약 (gov_governance.owner_block 확장):
  {
    "governed_by": "gov-governance-gate",
    "owner": {"team": "Finance Team"},
    "tool_binding": {                         # ← 동기화가 읽는 연결 명세
      "logical_name": "audit-report-mcp",     # Gateway target 이름 = MCP prefix
      "lambda_function": "gov-audit-report",  # 백엔드 Lambda (ARN은 live 조회)
      "tool": {"name": "audit_report", "description": "...", "inputSchema": {...}},
      "scope": {"boundary": "financial"}      # financial-only면 boundary, permit-all이면 생략
    }
  }
"""

from __future__ import annotations

import json
import sys
import time

import boto3
from botocore.exceptions import ClientError

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
lam = boto3.client("lambda", region_name=REGION)
sts = boto3.client("sts", region_name=REGION)

GATEWAY_NAME = "gov-shared-gateway"
ENGINE_NAME = "gov_shared_gateway_engine"

# ---- 메타 이원화 (AWS Agent Registry Deep Dive 기준) ----------------------------
# MCP server inlineContent는 공식 MCP schema(name/description/version)에 엄격히 부합해야
# 하므로 임의 _governance 키를 거부한다(라이브 확인). record엔 tags 필드도 없다. 따라서
# 거버넌스 메타는 description에 둘 수밖에 없는데, PDF 검색성을 해치지 않도록
# **자연어 본문 + GOV_MARKER 뒤 JSON**으로 합성한다. 검색 인덱스는 자연어를 잡고,
# 거버넌스 코드는 마커 뒤 JSON을 파싱한다(description 4096자 한도 내).
GOV_MARKER = "\n\n[governance] "


def compose_description(natural_language: str, meta: dict) -> str:
    """검색용 자연어 + [governance] JSON 합성."""
    return f"{natural_language}{GOV_MARKER}{json.dumps(meta, ensure_ascii=False)}"


def parse_governance(description: str) -> dict:
    """description의 [governance] 마커 뒤 JSON 파싱. 없으면 {} (구 전체-JSON도 폴백)."""
    desc = description or ""
    if GOV_MARKER in desc:
        try:
            return json.loads(desc.split(GOV_MARKER, 1)[1])
        except (ValueError, IndexError):
            return {}
    try:  # 폴백: 구 규약(description 전체가 거버넌스 JSON)
        return json.loads(desc)
    except (ValueError, TypeError):
        return {}


# ---- live 조회 (하드코딩 0) ----------------------------------------------------
_cache: dict = {}


def gateway() -> dict:
    """gov gateway {id, arn} live 조회."""
    if "gw" not in _cache:
        gw = next(g for g in ctrl.list_gateways()["items"] if g["name"] == GATEWAY_NAME)
        # gatewayArn은 list_gateways엔 없고 get_gateway에만 있음 (라이브 확인).
        full = ctrl.get_gateway(gatewayIdentifier=gw["gatewayId"])
        _cache["gw"] = {"id": gw["gatewayId"], "arn": full["gatewayArn"]}
    return _cache["gw"]


def engine_id() -> str:
    if "eid" not in _cache:
        eng = next(p for p in ctrl.list_policy_engines()["policyEngines"]
                   if p["name"] == ENGINE_NAME)
        _cache["eid"] = eng.get("policyEngineId") or eng.get("id")
    return _cache["eid"]


def account_id() -> str:
    if "acct" not in _cache:
        _cache["acct"] = sts.get_caller_identity()["Account"]
    return _cache["acct"]


def lambda_arn(function_name: str) -> str:
    return lam.get_function(FunctionName=function_name)["Configuration"]["FunctionArn"]


def boundary_role_arn(boundary: str) -> str:
    """경계 harness 실행역할 = Cedar IamEntity principal (assumed-role 형식)."""
    return f"arn:aws:sts::{account_id()}:assumed-role/gov-{boundary}-role"


# ---- Gateway target (멱등) -----------------------------------------------------
def _find_target(logical_name: str) -> str | None:
    gid = gateway()["id"]
    for t in ctrl.list_gateway_targets(gatewayIdentifier=gid).get("items", []):
        if t["name"] == logical_name:
            return t.get("targetId")
    return None


def ensure_target(binding: dict) -> tuple[str, bool]:
    """tool_binding 명세대로 Gateway target 생성. 이미 있으면 skip. → (targetId, created?)."""
    gid = gateway()["id"]
    logical = binding["logical_name"]
    existing = _find_target(logical)
    if existing:
        return existing, False
    resp = ctrl.create_gateway_target(
        gatewayIdentifier=gid,
        name=logical,
        description=f"gov sync target for {logical} (Phase 8 동기화)",
        targetConfiguration={"mcp": {"lambda": {
            "lambdaArn": lambda_arn(binding["lambda_function"]),
            "toolSchema": {"inlinePayload": [binding["tool"]]}}}},
        credentialProviderConfigurations=[{"credentialProviderType": "GATEWAY_IAM_ROLE"}])
    return resp["targetId"], True


def delete_target(logical_name: str) -> bool:
    """Gateway target 삭제. 없으면 무해. → 삭제했으면 True."""
    tid = _find_target(logical_name)
    if not tid:
        return False
    ctrl.delete_gateway_target(gatewayIdentifier=gateway()["id"], targetId=tid)
    return True


# ---- Cedar 정책 (멱등) ---------------------------------------------------------
def _action_id(logical_name: str, tool_name: str) -> str:
    """Cedar action id = '<target>___<tool>' (Gateway tool 호출 액션 명명 규약)."""
    return f"{logical_name}___{tool_name}"


def _find_policy(name: str) -> str | None:
    for p in ctrl.list_policies(policyEngineId=engine_id()).get("policies", []):
        if p.get("name") == name:
            return p.get("policyId") or p.get("id")
    return None


def _put_policy(name: str, statement: str) -> tuple[str, bool]:
    """이름의 Cedar 정책 보장(멱등). 있으면 skip. → (policyId, created?)."""
    existing = _find_policy(name)
    if existing:
        return existing, False
    resp = ctrl.create_policy(policyEngineId=engine_id(), name=name,
                              definition={"cedar": {"statement": statement}})
    return (resp.get("policyId") or resp.get("id")), True


def _delete_policy(name: str) -> bool:
    pid = _find_policy(name)
    if not pid:
        return False
    ctrl.delete_policy(policyEngineId=engine_id(), policyId=pid)
    return True


def ensure_policies(binding: dict) -> list[str]:
    """tool_binding scope대로 Cedar permit(+scoped forbid) 보장. 생성한 정책명 리스트 반환.

    scope.boundary 있으면 = financial-only 패턴(cost_report와 동일):
      permit(principal == <boundary-role>, action == <tool>, resource == <gateway>)
      forbid(principal, action == <tool>, resource == <gateway>) unless { principal == <boundary-role> }
    scope 없으면 permit-all:
      permit(principal, action == <tool>, resource == <gateway>)
    """
    gw_arn = gateway()["arn"]
    logical = binding["logical_name"]
    action = _action_id(logical, binding["tool"]["name"])
    res = f'AgentCore::Gateway::"{gw_arn}"'
    act = f'AgentCore::Action::"{action}"'
    base = logical.replace("-", "_")
    created = []

    scope = binding.get("scope") or {}
    boundary = scope.get("boundary")
    if boundary:
        principal = f'AgentCore::IamEntity::"{boundary_role_arn(boundary)}"'
        permit = f"permit(\n  principal == {principal},\n  action == {act},\n  resource == {res}\n);"
        forbid = (f"forbid(\n  principal,\n  action == {act},\n  resource == {res}\n) "
                  f"unless {{\n  principal == {principal}\n}};")
        for nm, stmt in [(f"gov_{base}_permit_{boundary}", permit),
                         (f"gov_{base}_forbid_non_{boundary}", forbid)]:
            _, c = _put_policy(nm, stmt)
            if c:
                created.append(nm)
    else:
        permit = f"permit(\n  principal,\n  action == {act},\n  resource == {res}\n);"
        nm = f"gov_{base}_permit_all"
        _, c = _put_policy(nm, permit)
        if c:
            created.append(nm)
    return created


def remove_policies(binding: dict) -> list[str]:
    """permit 제거(forbid는 유지 = 확실한 차단). 삭제한 정책명 리스트."""
    logical = binding["logical_name"]
    base = logical.replace("-", "_")
    scope = binding.get("scope") or {}
    boundary = scope.get("boundary")
    removed = []
    permit_names = ([f"gov_{base}_permit_{boundary}"] if boundary
                    else [f"gov_{base}_permit_all"])
    for nm in permit_names:
        if _delete_policy(nm):
            removed.append(nm)
    return removed


# ---- 동기화 진입점 -------------------------------------------------------------
def read_binding(rid: str, recid: str) -> dict | None:
    """description의 [governance] 메타에서 tool_binding 명세를 읽는다."""
    desc = ctrl.get_registry_record(registryId=rid, recordId=recid).get("description", "") or ""
    return parse_governance(desc).get("tool_binding")


def sync_record(rid: str, recid: str) -> dict:
    """★ APPROVED record → Gateway target + Cedar permit (멱등). 동기화 결과 반환.

    승인 워크플로(gov_governance.approve_gate)가 APPROVED 직후 호출한다.
    tool_binding 없는 record(예: 데모용 noop)는 동기화 대상 아님 → skip.
    """
    binding = read_binding(rid, recid)
    if not binding:
        return {"synced": False, "reason": "tool_binding 메타 없음 (동기화 대상 아님)"}
    tid, created = ensure_target(binding)
    time.sleep(2)
    policies = ensure_policies(binding)
    return {"synced": True, "logical_name": binding["logical_name"],
            "targetId": tid, "target_created": created, "policies_created": policies}


def kill_switch(rid: str, recid: str) -> dict:
    """★ DEPRECATED record → Gateway target 삭제 + permit 제거 (forbid 유지 = 차단)."""
    binding = read_binding(rid, recid)
    if not binding:
        return {"killed": False, "reason": "tool_binding 메타 없음"}
    removed_policies = remove_policies(binding)
    target_deleted = delete_target(binding["logical_name"])
    return {"killed": True, "logical_name": binding["logical_name"],
            "target_deleted": target_deleted, "policies_removed": removed_policies}


# ---- tool_binding 명세 빌더 (descriptor server inlineContent의 _governance에 심을 메타) ---
def tool_binding_meta(owner_team: str, logical_name: str, lambda_function: str,
                      tool: dict, boundary: str | None = None) -> dict:
    """_governance 메타 — owner + tool_binding. 메타 이원화(AWS Registry Deep Dive):
    description은 검색용 자연어로 두고 이 메타는 descriptor server inlineContent에 심는다."""
    meta = {"governed_by": "gov-governance-gate", "owner": {"team": owner_team},
            "tool_binding": {"logical_name": logical_name,
                             "lambda_function": lambda_function, "tool": tool}}
    if boundary:
        meta["tool_binding"]["scope"] = {"boundary": boundary}
    return meta


# ---- 데모: 등록 ≠ 연결 전체 라이프사이클 (audit_report tool) --------------------
# audit_report tool 연결 명세 (financial-only). cost_report와 동일 scoping 패턴.
DEMO_TOOL = {
    "name": "audit_report",
    "description": "Return the governance audit report (Allow/Deny summary + approved assets). Financial boundary only.",
    "inputSchema": {"type": "object",
                    "properties": {"period": {"type": "string", "description": "YYYY-MM (default 최근월)."}},
                    "required": []},
}
DEMO_NAME = "gov-audit-report"          # registry record 이름
DEMO_LOGICAL = "audit-report-mcp"       # Gateway target 이름 = MCP prefix
DEMO_LAMBDA = "gov-audit-report"        # 백엔드 Lambda


def _registry_id() -> str:
    cf = boto3.client("cloudformation", region_name=REGION)
    outs = cf.describe_stacks(StackName="GovRegistryStack")["Stacks"][0].get("Outputs", [])
    return next(o["OutputValue"] for o in outs if o["OutputKey"] == "GovRegistryId")


def _make_audit_record(rid: str) -> str:
    """audit_report record 생성(DRAFT). 메타 이원화: description = 자연어(검색) +
    [governance] 마커 뒤 JSON(owner+tool_binding). MCP server schema는 임의 키를
    거부하므로 메타는 description에 합성해 둔다(compose_description)."""
    meta = tool_binding_meta(owner_team="Finance Team", logical_name=DEMO_LOGICAL,
                             lambda_function=DEMO_LAMBDA, tool=DEMO_TOOL, boundary="financial")
    # ★ MCP server inlineContent의 description은 maxLength=100 (라이브 확인). 초과 시
    #   "Schema validation failed ... schema version 2025-12-11" ValidationException.
    #   검색용 풍부한 설명은 record의 description(4096자)에 두고, 여기 server desc는 짧게.
    server_inline = json.dumps({"name": f"io.gov/{DEMO_NAME}",
        "description": "Governance audit report MCP (financial boundary).",  # <=100자
        "version": "1.0.0"})
    tools_inline = json.dumps({"tools": [DEMO_TOOL]})
    nl = ("Governance audit report tool for the financial boundary: Allow/Deny decision "
          "summary and approved-asset inventory. Keywords: audit, governance, compliance, "
          "Allow/Deny decisions, approved assets.")
    resp = ctrl.create_registry_record(
        registryId=rid, name=DEMO_NAME,
        description=compose_description(nl, meta),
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


def _invoke_audit(label: str) -> str:
    """financial harness로 audit_report 호출 시도 → 결과 요약 (호출 가능/차단 판정)."""
    import gov_demo
    arn = gov_demo.harness_arn("financial")
    return gov_demo.invoke(arn, "Pull the governance audit report for last month.", label)


def demo_lifecycle() -> None:
    """등록 → (미연결)호출불가 → 승인+동기화 → 호출가능 → 폐기(kill switch) → 호출불가."""
    rid = _registry_id()
    print("=" * 72)
    print("gov 승인↔런타임 동기화 데모 (Phase 8, C0·E1) — 등록 ≠ 연결")
    print("=" * 72)
    print(f"gov-registry: {rid}  |  tool: {DEMO_LOGICAL} (financial-only)\n")

    # 0) 기존 잔재 정리 (멱등 재실행 위해)
    print("[0] 사전 정리 (이전 데모 잔재 제거)")
    kb = {"logical_name": DEMO_LOGICAL, "scope": {"boundary": "financial"}}
    print(f"    target 삭제={delete_target(DEMO_LOGICAL)}, permit 제거={remove_policies(kb)}")
    _delete_policy(f"gov_{DEMO_LOGICAL.replace('-','_')}_forbid_non_financial")
    time.sleep(3)

    # 1) 등록만 (DRAFT) — Gateway 연결 없음
    print("\n[1] audit_report record 등록 (DRAFT) — Gateway target/Cedar 없음")
    recid = _make_audit_record(rid)
    print(f"    recordId={recid}, target 존재? {_find_target(DEMO_LOGICAL) is not None} (없어야 정상)")

    # 2) 미연결 상태에서 호출 시도 → 실패 기대
    print("\n[2] 미연결 상태에서 financial harness가 audit_report 호출 시도")
    print(f"    {_invoke_audit('audit-before-sync')}")
    print("    → tool이 Gateway에 없으니 호출 불가 (등록 ≠ 연결)")

    # 3) 승인 + 동기화 (gov_governance.approve_gate가 sync_record 호출)
    print("\n[3] 거버넌스 게이트 통과 → APPROVED → 동기화 (target+Cedar permit 생성)")
    res = sync_record(rid, recid)  # 데모는 동기화만 직접(게이트는 gov_governance가 검증)
    ctrl.submit_registry_record_for_approval(registryId=rid, recordId=recid)
    time.sleep(2)
    ctrl.update_registry_record_status(registryId=rid, recordId=recid, status="APPROVED",
                                       statusReason="Phase 8 동기화 데모")
    print(f"    동기화 결과: {res}")
    time.sleep(8)  # target/policy 활성화 대기

    # 4) 연결 후 호출 → 성공 기대
    print("\n[4] 동기화 후 financial harness가 audit_report 호출")
    print(f"    {_invoke_audit('audit-after-sync')}")
    print("    → 동기화로 연결됐으니 호출 가능 ✅")

    # 5) 폐기 (kill switch) → target 삭제 + permit 제거
    print("\n[5] DEPRECATED → kill switch (target 삭제 + Cedar permit 제거)")
    ctrl.update_registry_record_status(registryId=rid, recordId=recid, status="DEPRECATED",
                                       statusReason="Phase 8 kill switch 데모")
    ks = kill_switch(rid, recid)
    print(f"    kill switch 결과: {ks}")
    time.sleep(8)

    # 6) 폐기 후 호출 → 다시 실패 기대
    print("\n[6] kill switch 후 호출 시도")
    print(f"    {_invoke_audit('audit-after-kill')}")
    print("    → target 삭제됐으니 다시 호출 불가 ⛔")

    print("\n핵심: Registry 승인은 '검색 가능'일 뿐. 동기화(C0)가 Gateway+Cedar에 반영해야")
    print("      비로소 호출 가능. 폐기(E1)는 역방향 — 진짜 차단은 Gateway/Cedar에서.")


if __name__ == "__main__":
    import sys as _sys
    if "--demo" in _sys.argv:
        demo_lifecycle()
    else:
        # 단독 점검 — live 조회가 되는지 확인 (부수효과 없음)
        print("gateway:", gateway())
        print("engine:", engine_id())
        print("account:", account_id())
        print("financial role:", boundary_role_arn("financial"))
        print("audit-report target 존재?", _find_target(DEMO_LOGICAL) is not None)
