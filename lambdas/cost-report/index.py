"""gov cost_report tool -- financial 권한경계 전용 (scoped).

Gateway MCP target `cost-report-mcp`의 백엔드. 비용 리포트를 흉내내는 **mock**
Lambda -- canned JSON을 반환한다(외부 의존성 0).

Cedar 정책이 이 tool을 gov-financial-role principal에게만 permit하고, 그 외
권한경계(security/engineering)는 forbid한다. 이 Lambda는 인가가 이미 통과한
호출만 받는다고 가정한다(통제는 Gateway+Cedar가 담당).

Phase 5에서 이 handler 내부만 실제 Cost Explorer(`boto3.client('ce')
.get_cost_and_usage(...)`)로 교체한다. Gateway target 이름·Cedar action
(`cost-report-mcp___cost_report`)은 불변 -> Enforcement 재검증 불필요.
단 실 API는 응답이 매번 달라지므로 데모는 결정적 백업 병행(gov.md/메모리 교훈).

MCP tool 입력 스키마:
    { "granularity": "MONTHLY|DAILY", optional, default "MONTHLY" }
"""

from __future__ import annotations

import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# 비용 리포트(canned). financial 경계만 Cedar permit으로 도달 가능.
_CANNED = {
    "period": "2026-05",
    "currency": "USD",
    "total": 48213.77,
    "by_service": [
        {"service": "Amazon EKS", "amount": 18420.10},
        {"service": "Amazon EC2", "amount": 12903.55},
        {"service": "Amazon Bedrock", "amount": 9981.42},
        {"service": "Amazon S3", "amount": 3122.018},
        {"service": "Other", "amount": 3786.67},
    ],
}


def handler(event, _context):
    granularity = (event or {}).get("granularity", "MONTHLY")
    logger.info("cost_report granularity=%r", granularity)
    return {
        "granularity": granularity,
        "report": _CANNED,
        "source": "mock",  # Phase 5에서 Cost Explorer로 교체
    }
