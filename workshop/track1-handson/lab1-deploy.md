# Lab 1 — 인프라 배포

> 소요 ~15분 · 예상 비용 $0 (mock) · 선행 Lab 0

## 이 Lab에서 하는 것
CDK로 거버넌스 3평면 인프라(7스택)를 자기 계정에 배포한다.

## 1. 부트스트랩 (계정당 1회)
```bash
cd infra
npx cdk bootstrap
```

## 2. 배포
```bash
npx cdk deploy --all --require-approval never
```
기대: GovToolsStack · GovPolicyEngineStack · GovGatewayStack · GovPolicyStack ·
GovRegistryStack · GovControlStack · GovOpsStack 순서로 CREATE_COMPLETE.

## 3. 콘솔에서 확인
- CloudFormation → 7개 스택 CREATE_COMPLETE
- Bedrock AgentCore → Gateways: gov-shared-gateway / Harnesses: gov_security/engineering/financial_harness

## 4. 무엇이 배포됐나 (개념)
- **Gateway** (AWS_IAM inbound) — agent가 tool을 부르는 단일 관문
- **3 Harness** + 전용 IAM role — 권한경계(security/engineering/financial)
- **Cedar PolicyEngine** (ENFORCE) — tool 호출을 permit/forbid 판정
- **Registry** — agent/skill/mcp 카탈로그
- **mock tool Lambda** — org_search(전체 허용) / cost_report(financial만)

## 다음
[Lab 2 — 권한경계 차단](lab2-boundary-deny.md)
