"""gov audit_report tool -- financial 권한경계 전용 (scoped).

Gateway MCP target `audit-report-mcp`의 백엔드. 거버넌스 감사 리포트를 흉내내는
**mock** Lambda -- canned JSON을 반환한다(외부 의존성 0).

★ Phase 8 동기화 데모용 tool. cost_report/org_search와 달리 **CDK가 Gateway에
연결하지 않는다**(target·Cedar permit 없음). registry에 등록·승인된 뒤
동기화 파이프(gov_sync)가 비로소 Gateway target + Cedar permit을 만들어야
financial 경계가 호출할 수 있다 = "등록 ≠ 연결, 승인 후 동기화가 연결한다" 실연.

Cedar 정책(동기화가 생성): audit_report를 gov-financial-role principal에게만
permit. cost_report와 동일한 financial-only scoping 패턴.

MCP tool 입력 스키마:
    { "period": "YYYY-MM", optional, default 최근월 }
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# 거버넌스 감사 리포트(canned). financial 경계만 Cedar permit으로 도달 가능.
_CANNED = {
    "period": "2026-05",
    "summary": {
        "total_decisions": 1284,
        "allow": 1196,
        "deny": 88,
        "deny_rate": 0.069,
    },
    "top_denied_tools": [
        {"tool": "cost-report-mcp___cost_report", "boundary": "engineering", "count": 61},
        {"tool": "cost-report-mcp___cost_report", "boundary": "security", "count": 27},
    ],
    "approved_assets": [
        {"name": "gov-shared-mcp", "type": "MCP", "owner": "Platform Team"},
        {"name": "gov-finops-skill", "type": "AGENT_SKILLS", "owner": "Finance Team"},
    ],
}


def handler(event, _context):
    period = (event or {}).get("period", _CANNED["period"])
    logger.info("audit_report period=%r", period)
    return {
        "period": period,
        "report": _CANNED,
        "source": "mock",  # 거버넌스 감사 요약 (Allow/DenyDecisions + 승인자산)
    }
