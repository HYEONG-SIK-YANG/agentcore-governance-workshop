# Lab 6 — Platform Agent 오케스트레이션: 권한 0

> 소요 ~15분 (Platform Runtime 배포 포함) · 예상 비용 $0 · 선행 Lab 1

## 이 Lab에서 배우는 것
여러 경계를 아우르는 질문을 총괄하는 Platform Agent 는 하위에 "물어보기만" 한다.
tool 직접 실행·권한 위임 권한이 0 이다 (consultation-only).

## 1. Platform Agent Runtime 배포 (선행 필수)
`gov_orchestration.py` 는 `gov_platform_agent` Runtime 이 먼저 배포돼 있어야 동작한다
(없으면 즉시 "!! gov_platform_agent Runtime 없음" 으로 종료). 이 Runtime 은 CDK 가 아니라
스크립트로 배포한다.

CloudShell 에는 uv 가 기본 설치돼 있지 않다. 먼저 설치한다 (Lab 0 에서 이미 설치했다면 생략).
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env        # 또는 새 셸을 열어 PATH 반영
```

이제 Platform Agent Runtime 을 배포한다 (arm64 wheel 패키징 → S3 → CreateAgentRuntime, ~3분).
```bash
python scripts/deploy_platform_runtime.py
```

Runtime 이 READY 가 될 때까지 대기한다 (보통 1~2분). 상태 확인:
```bash
aws bedrock-agentcore-control list-agent-runtimes --region us-east-1 \
  --query "agentRuntimes[?agentRuntimeName=='gov_platform_agent'].status" --output text
```
`READY` 가 출력되면 다음 단계로.

## 2. 실행
```bash
python scripts/gov_orchestration.py
```

## 3. 기대 출력
```
[Q1] 단일 경계(financial) → 월별 클라우드 비용 응답
[Q2] "왜 EKS 비용이 늘었어?" → Platform 이 financial + engineering 양쪽에 consult → 통합 응답

A2A consultation-only 강제 (IAM scope):
  Platform 실행역할의 bedrock-agentcore 액션: [InvokeAgentRuntime, InvokeHarness]
  → InvokeHarness(consultation) 보유: True
  → CallTool/InvokeGateway(권한위임) 보유: False
  ✅ consultation-only 성립
```

## 4. 콘솔에서 증거 확인
IAM → gov-platform-role 정책 = InvokeHarness/InvokeAgentRuntime 만. CallTool 없음.

## 5. 왜 이렇게 되는가 (개념)
총괄 AI 가 하위 권한을 다 빨아들이면 권한 분리가 무너진다. Platform 은 오케스트레이션만 —
권한 행사는 각 harness 안에서만. "A2A = consultation 허용, privilege delegation 금지."

## 다음
[Lab 99 — 정리](lab99-cleanup.md) · 또는 [Track 2 고급(선택)](../track2-advanced/README.md)
