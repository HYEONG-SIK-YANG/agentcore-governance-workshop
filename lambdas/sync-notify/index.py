"""gov 승인 대기 통지 Lambda (Phase 8) — EventBridge "Pending Approval" 핸들러.

검증 게이트(8.0): Registry는 APPROVED를 EventBridge로 발행하지 않고
**"Pending Approval" 전이만** 발행한다(source=aws.bedrock-agentcore).
→ 이 Lambda는 "누가 승인을 기다리는가"를 Curator에게 통지한다(거버넌스 가시성).
   실제 런타임 연결(target+Cedar)은 승인 후 gov_sync가 한다.

이벤트 detail = {registryRecordId, registryId} (record 이름·메타는 없음)
→ get_registry_record로 조회해 owner/tool_binding을 통지 본문에 채운다.

데모에선 구조화 로그로 통지(실무: SNS publish 또는 Slack webhook).
SNS_TOPIC_ARN 환경변수가 있으면 publish.
"""

from __future__ import annotations

import json
import logging
import os

import boto3

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

ctrl = boto3.client("bedrock-agentcore-control")
sns = boto3.client("sns")
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "")


def handler(event, _context):
    detail = (event or {}).get("detail", {})
    rid = detail.get("registryId")
    recid = detail.get("registryRecordId")
    logger.info("Pending Approval event: registryId=%s recordId=%s", rid, recid)

    name, owner, has_binding = "?", None, False
    try:
        rec = ctrl.get_registry_record(registryId=rid, recordId=recid)
        name = rec.get("name", "?")
        desc = rec.get("description", "") or ""
        meta = json.loads(desc) if desc else {}
        owner = (meta.get("owner") or {}).get("team")
        has_binding = "tool_binding" in meta
    except Exception as e:  # noqa: BLE001 — 통지는 best-effort
        logger.warning("record 조회 실패: %s", e)

    msg = (f"[gov 승인 대기] record '{name}' 가 승인을 기다립니다.\n"
           f"  owner={owner or '없음(G2 위반 가능)'}, "
           f"tool_binding={'있음(승인 시 동기화 대상)' if has_binding else '없음'}\n"
           f"  → Curator는 owner+Eval PASS 확인 후 승인. 승인 시 gov_sync가 Gateway+Cedar 연결.")
    logger.info(msg)

    if SNS_TOPIC_ARN:
        sns.publish(TopicArn=SNS_TOPIC_ARN, Subject=f"gov 승인 대기: {name}", Message=msg)

    return {"notified": True, "record": name, "owner": owner, "has_tool_binding": has_binding}
