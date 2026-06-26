"""gov eks_restart tool -- engineering 권한경계 전용 (scoped).

Gateway MCP target `eks-mcp`의 백엔드. EKS 프로덕션 클러스터 재시작을 흉내내는
**mock** Lambda -- canned JSON을 반환한다(외부 의존성 0, 실제 EKS 미접촉).

★ D3(user-level Confused Deputy)용. gov-user-gateway(CUSTOM_JWT, OAuthUser principal)에
붙는다. Cedar 정책이 principal.getTag("groups")에 gov-engineering 자격이 있는
사용자에게만 permit하고, 그 외(financial 자격자 alice 등)는 forbid한다.
이 Lambda는 인가가 이미 통과한 호출만 받는다고 가정한다(통제는 Gateway+Cedar).

  - Alice(gov-financial)  → Cedar DENY → 이 핸들러 실행 안 됨 (deputy 우회 차단)
  - Bob  (gov-engineering)→ Cedar ALLOW → 아래 canned 응답 반환

고위험 액션(프로덕션 클러스터 재시작)이라 실제로는 절대 수행하지 않는다 -- 데모의
주인공은 "권한 없는 사용자의 호출이 tool에 도달하기 전에 막힌다"는 Cedar 판정이다.

MCP tool 입력 스키마:
    { "cluster": "<cluster name>", optional, default "prod-eks-001" }
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def handler(event, _context):
    cluster = (event or {}).get("cluster", "prod-eks-001")
    logger.info("eks_restart cluster=%r", cluster)
    # mock -- 실제 EKS API(eks:UpdateClusterConfig 등) 호출 없음. canned 결과만.
    return {
        "cluster": cluster,
        "action": "restart",
        "status": "restarted",
        "note": "mock -- no real EKS cluster touched",
        "source": "mock",
    }
