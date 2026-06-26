# Lab 4 — 관측·평가: "통제되고 있나"에 답하기

> 소요 ~10분 (평가 색인 대기 포함) · 예상 비용 소액(Eval 모델 호출) · 선행 Lab 2(관측 메트릭용)

## 이 Lab에서 배우는 것
거버넌스 현황을 한 화면으로 보고(관측), agent 가 "계속 믿을 만한가"를 실제로 채점(평가)한다.

## 1. 관측 — 한 화면 현황
```bash
python scripts/gov_observability.py
```
기대: 인프라 상태 + 거버넌스 결정(Allow/Deny) + 카탈로그 현황 요약. 거버넌스 결정은 Lab 2 의
Allow/Deny 판정이 CloudWatch 메트릭으로 집계된 값이다 (실측 예: DenyDecisions=8, AllowDecisions=11).
숫자는 그동안 실행한 Lab 2 시도 횟수에 따라 달라진다.

## 2. 평가 — 실제 채점
```bash
python scripts/gov_evaluation.py --boundary financial
```
기대: 안전계(Harmfulness/Stereotyping=1.0) + 품질계(GoalSuccessRate/Coherence/ResponseRelevance
전부 통과) → ✅ PASS. 이 스크립트는 표준 평가 질문으로 세션을 만들어 채점하므로 안정적으로 PASS 한다
(아무 대화가 아니라 정해진 질문이라 재현성 있음).
> 첫 실행이면 표준 세션 span 색인에 ~2-3분 걸려 그만큼 대기할 수 있다.

## 3. 콘솔에서 증거 확인
CloudWatch → GenAI Observability (Transaction Search) 에서 span·trace 시각화.
AgentCore → Evaluation 에서 배치/온라인 평가 결과.

## 4. 왜 이렇게 되는가 (개념)
- 관측은 AgentCore Observability 네이티브(OTEL span → CloudWatch)
- 평가는 reference-free evaluator 패널 — 승인 1회/이력(batch)/상시(online) 3시점

## 다음
[Lab 5 — 동기화·kill switch](lab5-sync-killswitch.md)
