# Lab 2 — 권한경계 tool 차단: "막으라고 한 적 없는데 Policy가 막는다"

> 소요 ~10분 · 예상 비용 $0 · 선행 Lab 1

## 이 Lab에서 배우는 것
engineering agent가 재무 데이터(cost_report)를 호출하면 Cedar가 거부한다.
agent를 믿지 않고 Policy가 판단한다 — 거버넌스의 핵심.

## 1. 실행
```bash
cd ..        # 리포 루트
python scripts/gov_demo.py
```

## 2. 기대 출력
```
                org_search    cost_report
  security    →   ✅ ALLOW        ❌ DENY
  engineering →   ✅ ALLOW        ❌ DENY   ← 경계 위반 차단 (핵심)
  financial   →   ✅ ALLOW        ✅ ALLOW
```

## 3. 콘솔에서 증거 확인
CloudWatch → Metrics → `bedrock-agentcore` → **DenyDecisions**.
dimension(TargetResource / OperationName=PartiallyAuthorizeActions / Mode=ENFORCE)에
거부 건수가 찍힌다. 같은 자리에 AllowDecisions도 확인.

## 4. 왜 이렇게 되는가 (개념)
- Gateway = AWS_IAM inbound, Cedar principal = harness IAM role ARN(`IamEntity`)
- Cedar 정책이 cost_report 를 `gov-financial-role` 에게만 permit (그 외 default-deny)
- engineering harness 가 호출해도 principal 이 다르므로 DENY + tools/list 에서 숨김

## 🔧 변경 챌린지 (선택)
[infra/lib/gov-policy-stack.ts](../../infra/lib/gov-policy-stack.ts) 의 cost_report permit
정책에서 허용 principal 을 financial → engineering 으로 바꿔 재배포해 보자.
```bash
# 편집 후
cd infra && npx cdk deploy GovPolicyStack --require-approval never
cd .. && python scripts/gov_demo.py
```
이제 engineering 의 cost_report 가 ✅ALLOW 로 뒤집힌다. **정책이 곧 통제**임을 직접 확인.
원복:
```bash
cd infra && git checkout lib/gov-policy-stack.ts && npx cdk deploy GovPolicyStack --require-approval never
```

## 다음
[Lab 3 — 승인 게이트](lab3-approval-gate.md)
