# -*- coding: utf-8 -*-
"""gov Governance 카탈로그 채우기 (B1~B4) — Registry에 거버넌스 대상 영속 등록.

gov.md 거버넌스 대상 4종(Agent / Agent Skill / MCP / Tool)을 gov-registry에
descriptorType별로 실제 등록하고 DRAFT→PENDING_APPROVAL→APPROVED 워크플로를 태운다.
이전 gov_demo.py의 registry_demo()는 시연 후 휘발이었으나, 이건 **영속**(삭제 안 함) +
멱등(같은 이름 record 있으면 재사용).

등록 대상 (현 인프라 자산 기준):
  - MCP:         gov-shared-mcp (org_search + cost_report tool)        [B1 내부 MCP]
  - A2A Agent:   gov-platform-agent (오케스트레이터 agent card)         [B4 Agent record]
  - AGENT_SKILLS: gov-finops-skill (FinOps 도메인 지식 번들)            [B3 Agent Skill]

★ 등록 ≠ 연결: 카탈로그 등록·승인은 discovery일 뿐, 런타임 통제는 Cedar(Enforcement).
하드코딩 ID 없음 — CFN에서 registryId 조회.

★ 메타 이원화 (AWS Agent Registry Deep Dive 기준):
  AWS Registry record엔 tags/metadata 필드가 없고 description+descriptors뿐이다.
  - description = **검색·발견용 자연어**("무엇을/어떤 문제" + 키워드). semantic/lexical 검색.
  - 거버넌스 메타(owner 등)는 descriptor inlineContent의 `_governance` 키로 분리해 보존
    → description을 JSON으로 오염시키지 않아 검색 관련성을 해치지 않는다.
  read_owner류는 이 _governance 경로에서 owner를 읽는다(gov_governance/gov_sync 참조).
"""

from __future__ import annotations

import json
import sys
import time

import boto3
from botocore.exceptions import ClientError

import gov_sync  # compose_description/parse_governance 공유 (메타 이원화)

sys.stdout.reconfigure(encoding="utf-8")

REGION = "us-east-1"
ctrl = boto3.client("bedrock-agentcore-control", region_name=REGION)
cf = boto3.client("cloudformation", region_name=REGION)


def registry_id() -> str:
    outs = cf.describe_stacks(StackName="GovRegistryStack")["Stacks"][0].get("Outputs", [])
    return next(o["OutputValue"] for o in outs if o["OutputKey"] == "GovRegistryId")


def existing_records(rid: str) -> dict:
    # ★ 응답 키는 'registryRecords' (records/recordSummaries 아님 — 라이브 확인).
    #   이 키를 틀리면 멱등이 깨져 중복 record가 쌓인다.
    r = ctrl.list_registry_records(registryId=rid)
    items = r.get("registryRecords", [])
    return {x.get("name"): x for x in items}


def wait_settled(rid: str, recid: str) -> str:
    for _ in range(15):
        s = ctrl.get_registry_record(registryId=rid, recordId=recid).get("status")
        if s in ("DRAFT", "CREATE_FAILED", "APPROVED", "PENDING_APPROVAL"):
            return s
        time.sleep(3)
    return s


def approve(rid: str, recid: str, reason: str) -> str:
    st = wait_settled(rid, recid)
    if st == "DRAFT":
        ctrl.submit_registry_record_for_approval(registryId=rid, recordId=recid)
        time.sleep(2)
    cur = ctrl.get_registry_record(registryId=rid, recordId=recid).get("status")
    if cur == "PENDING_APPROVAL":
        ctrl.update_registry_record_status(registryId=rid, recordId=recid,
                                           status="APPROVED", statusReason=reason)
        time.sleep(2)
    return ctrl.get_registry_record(registryId=rid, recordId=recid).get("status")


def ensure_record(rid: str, name: str, descriptor_type: str, descriptors: dict,
                  description: str, owner_team: str, reason: str, existing: dict) -> None:
    """record 보장(멱등).

    ★ 메타 이원화 (AWS Agent Registry Deep Dive 기준):
      - description = **검색·발견용 자연어**(무엇을/어떤 문제 + 키워드) + [governance] 마커
        뒤 owner JSON. PDF "Best practices for Registry Search": 설명이 풍부할수록
        semantic/lexical 관련성↑. 자연어가 검색 인덱스를 잡고, 마커 뒤 JSON이 거버넌스 메타.
      - MCP/A2A server schema가 임의 키를 거부하고 record에 tags 필드도 없어, 메타는
        description에 합성한다(gov_sync.compose_description / parse_governance 공유).
    """
    full_desc = gov_sync.compose_description(
        description, {"owner": {"team": owner_team}, "governed_by": "gov-catalog"})
    if name in existing:
        recid = existing[name].get("recordId")
        st = ctrl.get_registry_record(registryId=rid, recordId=recid).get("status")
        # description(자연어+[governance])을 PATCH. descriptors는 기존 tool 정의가 충실하고
        # PATCH 구조가 중첩 optionalValue라 description만 갱신.
        try:
            ctrl.update_registry_record(
                registryId=rid, recordId=recid,
                description={"optionalValue": full_desc})
            time.sleep(3)
            print(f"  [{name}] 이미 존재 ({st}) — description 자연어+거버넌스 갱신")
        except ClientError as e:
            print(f"  [{name}] update 실패: {e.response['Error']['Code']} {e.response['Error']['Message'][:120]}")
        cur = ctrl.get_registry_record(registryId=rid, recordId=recid).get("status")
        if cur != "APPROVED":
            print(f"     → 재승인: {approve(rid, recid, reason)}")
        return
    try:
        resp = ctrl.create_registry_record(
            registryId=rid, name=name, descriptorType=descriptor_type,
            description=full_desc,
            recordVersion="1.0", descriptors=descriptors)
        recid = resp["recordArn"].split("/")[-1]
        print(f"  [{name}] 생성 ({descriptor_type}) → 승인: {approve(rid, recid, reason)}")
    except ClientError as e:
        print(f"  [{name}] ❌ {e.response['Error']['Code']}: {e.response['Error']['Message'][:200]}")


def main() -> None:
    rid = registry_id()
    print("=" * 72)
    print("gov Governance 카탈로그 채우기 (B1~B4) — 거버넌스 대상 영속 등록")
    print("=" * 72)
    print(f"gov-registry: {rid}")
    for _ in range(20):
        if ctrl.get_registry(registryId=rid).get("status") == "READY":
            break
        time.sleep(6)
    existing = existing_records(rid)

    # --- B1: 내부 MCP (org_search + cost_report) ---
    # server inlineContent: 자연어 설명 + _governance(owner 메타 분리 보존).
    mcp_server = json.dumps({"name": "io.gov/gov-shared-mcp",
        "description": ("Shared MCP server for permission-boundary agents. Provides organization "
                        "document search and cloud cost reporting tools, governed by Cedar policy."),
        "version": "1.0.0",
        "_governance": {"owner": {"team": "Platform Team"}, "governed_by": "gov-catalog",
                        "boundary_scope": {"org_search": "all", "cost_report": "financial"}}})
    # complete tool definitions (PDF: "Provide complete tool definitions for MCP server").
    mcp_tools = json.dumps({"tools": [
        {"name": "org_search",
         "description": ("Search organization-wide documents, handbook, and policies. Returns top "
                         "matching documents with snippets. Available to all permission boundaries."),
         "inputSchema": {"type": "object",
                         "properties": {"query": {"type": "string", "description": "Free-text search query."},
                                        "size": {"type": "integer", "description": "Max hits (default 3)."}},
                         "required": ["query"]}},
        {"name": "cost_report",
         "description": ("Return the monthly cloud cost report broken down by AWS service. "
                         "Restricted by Cedar policy to the financial permission boundary only."),
         "inputSchema": {"type": "object",
                         "properties": {"granularity": {"type": "string", "description": "MONTHLY or DAILY (default MONTHLY)."}},
                         "required": []}}]})
    print("\n--- B1: 내부 MCP record ---")
    ensure_record(rid, "gov-shared-mcp", "MCP",
        {"mcp": {"server": {"schemaVersion": "2025-12-11", "inlineContent": mcp_server},
                 "tools": {"protocolVersion": "2024-11-05", "inlineContent": mcp_tools}}},
        ("Shared MCP server providing organization document search and cloud cost reporting "
         "for permission-boundary agents. Tools: org_search (all boundaries), cost_report "
         "(financial only via Cedar). Keywords: cost, billing, FinOps, document search, org policy."),
        "Platform Team", "Platform Team | 내부 MCP 카탈로그 등록", existing)

    # --- B4: Agent (A2A card, 0.3 스펙 — protocolVersion/preferredTransport/tags 필수) ---
    agent_card = json.dumps({
        "protocolVersion": "0.3.0",
        "name": "gov_platform_agent",
        "description": ("Control-plane orchestrator agent. Analyzes user intent, selects the relevant "
                        "permission boundaries (security/engineering/financial), consults each boundary's "
                        "harness for information, and integrates the results. Consultation-only: holds no "
                        "tool-execution permissions and cannot delegate privileges."),
        "version": "1.0.0", "url": "https://gov-platform-agent.internal/a2a",
        "preferredTransport": "JSONRPC",
        "capabilities": {"streaming": True},
        "defaultInputModes": ["text/plain"], "defaultOutputModes": ["text/plain"],
        "skills": [{"id": "orchestrate", "name": "Boundary Orchestration",
                    "description": ("Routes a cross-boundary question to the right harnesses, gathers "
                                    "their answers, and synthesizes a unified response without executing tools itself."),
                    "tags": ["governance", "orchestration", "multi-agent", "consultation"]}],
        "_governance": {"owner": {"team": "Platform Team"}, "governed_by": "gov-catalog",
                        "permission_model": "consultation-only (InvokeHarness only, no tool/Gateway access)"}})
    print("\n--- B4: Agent (A2A) record ---")
    ensure_record(rid, "gov-platform-agent", "A2A",
        {"a2a": {"agentCard": {"schemaVersion": "0.3.0", "inlineContent": agent_card}}},
        ("Control-plane orchestrator that routes cross-boundary questions to security/engineering/"
         "financial harnesses and integrates answers. Consultation-only, zero tool permissions. "
         "Keywords: orchestration, multi-agent, A2A, cross-boundary, intent routing."),
        "Platform Team", "Platform Team | Agent 카탈로그 등록", existing)

    # --- B3: Agent Skill (skillMd는 '---' frontmatter로 시작해야 함) ---
    skill_md = ("---\n"
                "name: gov-finops-skill\n"
                "description: FinOps cloud-cost analysis domain knowledge for the financial boundary\n"
                "---\n\n"
                "# FinOps Skill\n\n"
                "Cloud cost analysis domain knowledge for agents operating in the financial "
                "permission boundary. Use this skill to interpret cost reports, attribute spend, "
                "and recommend optimizations.\n\n"
                "## Capabilities\n"
                "- **Cost Explorer interpretation** — read and explain AWS Cost Explorer output\n"
                "- **Service-level breakdown** — attribute spend by AWS service (EKS, EC2, Bedrock, S3)\n"
                "- **Optimization heuristics** — surface rightsizing, Savings Plans, and idle-resource signals\n\n"
                "## When to use\n"
                "Invoke when a question involves cloud billing, cost trends, budget variance, or FinOps.\n")
    skill_def = json.dumps({"name": "gov-finops-skill", "version": "1.0.0",
        "description": ("FinOps domain knowledge bundle for the financial boundary: cost report "
                        "interpretation, service-level spend attribution, and optimization heuristics."),
        "_governance": {"owner": {"team": "Finance Team"}, "governed_by": "gov-catalog",
                        "boundary": "financial"}})
    print("\n--- B3: Agent Skill record ---")
    ensure_record(rid, "gov-finops-skill", "AGENT_SKILLS",
        {"agentSkills": {"skillMd": {"inlineContent": skill_md},
                         "skillDefinition": {"schemaVersion": "0.1.0", "inlineContent": skill_def}}},
        ("FinOps cloud-cost analysis domain knowledge for the financial boundary: Cost Explorer "
         "interpretation, service-level spend breakdown, optimization heuristics. "
         "Keywords: FinOps, cost, billing, spend, budget, optimization, Cost Explorer."),
        "Finance Team", "Finance Team | Agent Skill 카탈로그 등록", existing)

    # --- 최종 카탈로그 출력 ---
    print("\n" + "=" * 72)
    print("최종 카탈로그 (gov-registry)")
    print("=" * 72)
    time.sleep(5)  # list 반영 지연 흡수
    for rec in sorted(ctrl.list_registry_records(registryId=rid)["registryRecords"],
                      key=lambda x: x.get("name", "")):
        print(f"  {rec.get('name'):22s} | {rec.get('descriptorType'):12s} | {rec.get('status')}")
    print("\n★ 등록 ≠ 연결: 위 record는 카탈로그(discovery)일 뿐. 런타임 tool 통제는 Cedar.")


if __name__ == "__main__":
    main()
