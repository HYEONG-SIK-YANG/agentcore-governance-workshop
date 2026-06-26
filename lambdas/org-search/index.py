"""gov org_search tool -- permit-all (전 권한경계 허용).

Gateway MCP target `org-search-mcp`의 백엔드. 조직 위키/문서 검색을 흉내내는
**mock** Lambda -- canned JSON을 반환한다(외부 의존성 0: AOSS/DDB 없음).

Phase 5에서 이 handler 내부만 실제 백엔드(예: Kendra/OpenSearch)로 교체한다.
Gateway target 이름·Cedar action(`org-search-mcp___org_search`)은 불변이므로
Enforcement 메커니즘 재검증이 불필요하다.

MCP tool 입력 스키마:
    { "query": "<free text>", "size": <int, optional, default 3> }
"""

from __future__ import annotations

import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# 모든 권한경계가 접근 가능한 조직 공통 문서(canned). 결정적 데모를 위해 고정.
_CANNED = [
    {
        "id": "org-handbook-001",
        "title": "Employee Handbook — Code of Conduct",
        "snippet": "All staff must complete annual security awareness training...",
    },
    {
        "id": "org-handbook-014",
        "title": "Remote Work Policy",
        "snippet": "Eligible roles may work remotely up to 3 days per week...",
    },
    {
        "id": "org-it-techstack",
        "title": "Approved Technology Stack 2026",
        "snippet": "Container platform: ECS/EKS. IaC: AWS CDK. Observability: CloudWatch...",
    },
]


def handler(event, _context):
    query = (event or {}).get("query", "")
    size = int((event or {}).get("size", 3) or 3)
    logger.info("org_search query=%r size=%d", query, size)
    hits = _CANNED[: max(1, min(size, len(_CANNED)))]
    return {
        "query": query,
        "hits": hits,
        "source": "mock",  # Phase 5에서 실 백엔드로 교체
    }
