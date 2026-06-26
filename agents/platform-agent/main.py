"""gov_platform_agent — Control Plane 오케스트레이터 (Strands + AgentCore Runtime).

gov.md §5: Platform Agent는 Super Agent가 아니다. tool 없음·권한 없음.
intent 분석 → 권한경계(security/engineering/financial) 선택 → 해당 harness에
**consultation**(정보 요청) → 결과 통합. **실제 tool 실행 권한은 0** — 비용/보안/
운영 데이터는 각 경계 harness 내부에서만 Cedar 통제 하에 실행된다.

A2A consultation-only (gov.md §6):
  - 허용: 경계 harness에 "정보를 물어본다" (consult_boundary tool = InvokeHarness)
  - 금지: Platform이 직접 tool(cost_report 등) 실행 → IAM으로 차단(Gateway 권한 0).
    즉 Platform은 "엔지니어링 agent야, 노드 늘었어?"는 물어도 "EKS 재시작해"처럼
    권한을 행사시킬 수 없다. 정보 교환 O, 권한 위임 X.

배포: Direct code deployment(ZIP, Docker 불필요). entryPoint=main.py.
경계 harness ARN은 환경변수(GOV_SECURITY_HARNESS_ARN 등)로 CDK/배포 스크립트가 주입.
"""

from __future__ import annotations

import json
import os

import boto3
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent, tool
from strands.models import BedrockModel

app = BedrockAgentCoreApp()

REGION = os.environ.get("AWS_REGION", "us-east-1")
MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "us.anthropic.claude-haiku-4-5-20251001-v1:0")

# 권한경계 → harness ARN (환경변수 주입). Platform은 이 셋만 consultation 가능.
BOUNDARY_HARNESS = {
    "security": os.environ.get("GOV_SECURITY_HARNESS_ARN", ""),
    "engineering": os.environ.get("GOV_ENGINEERING_HARNESS_ARN", ""),
    "financial": os.environ.get("GOV_FINANCIAL_HARNESS_ARN", ""),
}

_agentcore = boto3.client("bedrock-agentcore", region_name=REGION)


@tool
def consult_boundary(boundary: str, question: str) -> str:
    """Consult a permission-boundary agent for information (A2A consultation-only).

    Use this to ASK a boundary agent (security / engineering / financial) for
    information it can access. This is consultation only — you request information,
    you never make the boundary agent perform privileged actions on your behalf.
    Each boundary agent runs its own tools under Cedar policy; you have no tools
    of your own.

    Args:
        boundary: one of "security", "engineering", "financial".
        question: the information request to send to that boundary agent.
    """
    arn = BOUNDARY_HARNESS.get(boundary)
    if not arn:
        return f"[error] unknown or unconfigured boundary: {boundary!r}. " \
               f"valid: {[b for b, a in BOUNDARY_HARNESS.items() if a]}"
    try:
        r = _agentcore.invoke_harness(
            harnessArn=arn,
            runtimeSessionId=f"gov-platform-consult-{boundary}-000000000000",
            messages=[{"role": "user", "content": [{"text": question}]}],
        )
    except Exception as e:  # noqa: BLE001
        import traceback
        print(f"CONSULT_ERROR boundary={boundary} type={type(e).__name__} msg={str(e)[:400]}", flush=True)
        traceback.print_exc()
        return f"[consult error: {type(e).__name__}] {str(e)[:300]}"
    text = ""
    for ev in r.get("stream", []):
        if "contentBlockDelta" in ev:
            text += ev["contentBlockDelta"].get("delta", {}).get("text", "")
    return text.strip() or "[no response from boundary agent]"


_SYSTEM_PROMPT = (
    "You are gov_platform_agent, the control-plane orchestrator of an enterprise "
    "agent governance platform. You have NO tools of your own except consult_boundary, "
    "and NO permissions to touch data directly.\n\n"
    "Your job:\n"
    "1. Analyse the user's intent.\n"
    "2. Decide which permission boundary(ies) — security, engineering, financial — "
    "should handle it.\n"
    "3. Use consult_boundary to ASK each relevant boundary agent for information.\n"
    "4. Integrate their answers into one response.\n\n"
    "Rules:\n"
    "- You never execute tools (cost reports, security scans, etc.) yourself. You only "
    "ask boundary agents, which run their own tools under policy.\n"
    "- A2A is consultation only: ask for information, never instruct a boundary agent "
    "to perform a privileged action on your behalf.\n"
    "- If a question spans multiple boundaries (e.g. 'why did EKS cost rise?' needs "
    "financial cost data AND engineering scaling info), consult each and synthesise."
)

_model = BedrockModel(model_id=MODEL_ID, temperature=0.2, streaming=True)
_agent = Agent(model=_model, system_prompt=_SYSTEM_PROMPT, tools=[consult_boundary])


@app.entrypoint
async def handler(request):
    """AgentCore Runtime entrypoint. request payload: {"prompt": "..."}."""
    prompt = (request or {}).get("prompt") or (request or {}).get("text") or ""
    if not prompt:
        yield "[error] no prompt provided"
        return
    async for event in _agent.stream_async(prompt):
        # Strands stream events → text deltas
        if isinstance(event, dict):
            data = event.get("data")
            if data:
                yield data
        else:
            yield event


if __name__ == "__main__":
    app.run()
