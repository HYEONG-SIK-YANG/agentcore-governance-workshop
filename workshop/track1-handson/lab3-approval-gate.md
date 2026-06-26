# Lab 3 — 승인 게이트: "검증·소유자 없는 agent는 못 붙는다"

> 소요 ~10분 (평가 색인 대기 포함) · 예상 비용 소액(Eval 모델 호출) · 선행 Lab 1

## 이 Lab에서 배우는 것
Registry 에 agent 를 등록해도 자동 승인되지 않는다. 소유자(owner)가 있고
평가(Evaluation)를 통과해야만 APPROVED. 미달은 사유와 함께 REJECTED.

## 1. 실행
```bash
python scripts/gov_governance.py
```
> 참고: `gov-eval-approved` 케이스의 G3 평가는 financial harness 에 '표준 평가 질문'을
> 자동으로 던져 세션을 만든 뒤 채점한다(재현성 확보 — 아무 대화가 아니라 정해진 질문).
> 따라서 이 케이스 실행 시 financial harness invoke + span 색인이 내부적으로 일어나며,
> 첫 실행이면 색인에 ~2-3분 걸려 그만큼 대기할 수 있다.

## 2. 기대 출력
```
gov-eval-noowner   → ❌ REJECTED (G2: owner 없음)
gov-eval-faileval  → ❌ REJECTED (G3: 평가기록 없는 신규 agent, 경계명 newcomer)
gov-eval-approved  → ✅ APPROVED (financial, owner + Eval 실제 PASS)
```

## 3. 콘솔에서 증거 확인
Bedrock AgentCore → Registry → records. 각 레코드의 status(APPROVED/REJECTED)와
statusReason(거부 사유)을 확인. REJECTED 는 discovery 에서 자동 제외된다.

## 4. 왜 이렇게 되는가 (개념)
- G2 Ownership 게이트 — owner 메타 없으면 거부
- G3 Evaluation 게이트 — 평가기록(표준 세션)이 없거나 안전·품질 기준 미충족 시 거부
  (faileval 케이스는 평가된 적 없는 신규 agent라 평가 미수행 → 자연히 FAIL)
- 승인 흐름 DRAFT → PENDING → APPROVED/REJECTED (AWS 정석)

## 다음
[Lab 4 — 관측·평가](lab4-observability-eval.md)
