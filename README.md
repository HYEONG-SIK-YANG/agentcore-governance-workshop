# 엔터프라이즈 AI Agent 거버넌스 워크샵 — Amazon Bedrock AgentCore

> "Agent를 믿지 않는다. Policy가 판단한다."
> 권한경계(permission boundary) 단위로 AI Agent를 등록·승인·격리·통제·관측하는
> 중앙집중 거버넌스를, AgentCore 네이티브 기능만으로 구축하는 hands-on 워크샵.

## 왜 이 워크샵인가

기업이 AI Agent를 **여러 개** 배포하는 순간, 기존 IAM/RBAC로는 풀리지 않는 통제 문제가
생긴다 — 누가 어떤 agent를 쓰는지, agent가 무슨 데이터를 건드리는지, 검증은 됐는지,
폭주하면 어쩌는지, 사고 추적은 되는지.

RBAC는 "사람이 한 번에 하나, 신중히" 쓴다고 가정하지만, agent는 **자율적으로 수백 번,
tool을 조합해, 사용자 권한을 그대로 들고** 쓴다. 이 새로운 위험을 **Amazon Bedrock
AgentCore의 네이티브 기능만으로** — 별도 거버넌스 솔루션 구축 없이 — 해소하는 방법을
직접 배포하며 배운다.

**기업의 6대 통제불능 → 거버넌스의 답:**

| # | 통제불능 | 거버넌스의 답 |
|---|---|---|
| ① | 누가 어떤 agent를 쓰는지 모름 (Shadow AI) | Registry 중앙 카탈로그 |
| ② | agent가 아무 데이터나 건드릴까 | Cedar 권한경계 tool 차단 |
| ③ | 검증·소유자 없는 agent가 막 붙음 | 승인 게이트 (owner + Evaluation) |
| ④ | agent 폭주로 비용 폭발 | harness 하드캡 |
| ⑤ | 사람이 agent로 권한 우회 | 사용자 신원 Cedar 판정 |
| ⑥ | 무슨 일이 있었는지 추적 안 됨 | 네이티브 관측·감사 |

> 배경·아키텍처·"왜 따로 필요한가"의 전체 서사 → **[Track 0 개요](workshop/track0-overview/)**
> · 깊이 있는 참조 → [아키텍처](docs/architecture.md) · [핵심 개념](docs/concepts.md)

## 누구를 위한 워크샵인가

| 트랙 | 대상 | 내용 | 소요 |
|---|---|---|---|
| **Track 0 — 개요** | C레벨 · SA · 의사결정자 | 왜 거버넌스가 필요한가 (6대 통제불능 → 해법) | 15분 |
| **Track 1 — 실습** | 개발자 · 운영자 | 자기 AWS 계정에 배포하고 시나리오 직접 실행 | 60~90분 |
| **Track 2 — 고급(선택)** | 신원 심화 관심자 | 사용자 신원 기반 통제 (D3/OBO, Okta 필요) | 30분+ |

- Track 0: [workshop/track0-overview/](workshop/track0-overview/)
- Track 1: [workshop/track1-handson/](workshop/track1-handson/)
- Track 2: [workshop/track2-advanced/](workshop/track2-advanced/)

## 빠른 시작 (Track 1)

> 권장 환경: **AWS CloudShell** (브라우저만 있으면 됨, 환경 함정 없음)

```bash
git clone <THIS_REPO_URL>
cd agentcore-governance-workshop/infra
npm install
npx cdk bootstrap          # 계정당 1회
npx cdk deploy --all       # 7스택 배포 (~15분)
```
배포 후 [Lab 2](workshop/track1-handson/lab2-boundary-deny.md)부터 시나리오 실행.

## 아키텍처 — 3평면 거버넌스

| 평면 | 책임 | 리소스 |
|---|---|---|
| 🟢 Enforcement | 권한경계 격리·tool 인가·폭주차단 | harness+IAM role · Gateway(AWS_IAM) · Cedar |
| 🟡 Governance | 등록·승인·소유·평가 | Registry |
| 🔴 Control | 오케스트레이션(권한 0)·A2A | Platform Agent |

상세: [docs/architecture.md](docs/architecture.md) · [docs/concepts.md](docs/concepts.md)

## 비용

mock tool을 사용하므로 런타임 비용은 **거의 0**입니다. (Lab 4의 Evaluation만 Bedrock
모델 호출로 소액 발생.) 워크샵 종료 후 [Lab 99 정리](workshop/track1-handson/lab99-cleanup.md)로
모든 리소스를 삭제하세요.

## 정리

```bash
cd infra && npx cdk destroy --all
cd .. && python scripts/cleanup_all.py
```

## 라이선스

[MIT-0](LICENSE).
