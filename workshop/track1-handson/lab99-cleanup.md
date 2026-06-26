# Lab 99 — 완전 정리

> 소요 ~10분 · 비용 절감 · 선행 모든 Lab 종료 후

## 이 Lab에서 하는 것
워크샵에서 만든 모든 리소스를 삭제해 비용을 0으로 되돌린다.

> ⚠️ **순서가 중요하다 — `cleanup_all.py` 를 먼저, `cdk destroy` 를 나중에.**
> 데모(Lab 5 동기화·kill switch)가 만든 잔여 Cedar 정책이 PolicyEngine 에 남아 있으면
> `cdk destroy` 가 *"Policy engine still contains 1 policy"* 로 DELETE_FAILED 가 난다.
> 또 런타임에 등록된 registry record 도 destroy 를 막을 수 있다. `cleanup_all.py` 가
> 이 동적 잔여(정책·target·record·비-CDK 런타임·좀비 harness)를 먼저 비워줘야
> 그 다음 `cdk destroy` 가 빈 스택만 깔끔히 지운다.

## 1. 동적 잔여 먼저 정리
```bash
python scripts/cleanup_all.py
```
AgentCore harness/gateway/policy-engine 은 CDK custom-resource 라 비동기 삭제 타이밍 때문에
잔재(특히 DELETE_FAILED 좀비 harness)가 남을 수 있고, Lab 6 의 Platform Runtime 처럼 스크립트로
만든 비-CDK 리소스는 CDK 가 모른다. 이 스크립트가 전부 live 조회해 정리한다 (멱등, 재실행 안전).

삭제 대상 (gov-* 전부):
1. Registry 레코드 + registry 자체
2. Agent Runtime — `gov_platform_agent` 등 비-CDK 배포분
3. Harness — 좀비(DELETE_FAILED) 포함, 이름 회수까지 소멸 대기(최대 ~6분)
4. Gateway + target — 공유/유저 게이트웨이
5. PolicyEngine + 정책 — 정책 먼저 비우고 engine 삭제(ConflictException 회피)
6. runtime 로그그룹 — `/aws/bedrock-agentcore/runtimes/*` 의 gov_ 로그(옛 세션이 평가 선택 오염 방지)

## 2. 인프라(빈 스택) 삭제
```bash
cd infra
npx cdk destroy --all --force
```
기대: 7개 스택 DELETE_COMPLETE. (1단계로 동적 잔여가 비었으므로 PolicyEngine/Registry 스택도
DELETE_FAILED 없이 지워진다. 혹시 잔재로 한 스택이 DELETE_FAILED 면 `cleanup_all.py` 를 한 번 더
돌리고 `cdk destroy` 를 재실행하면 된다.)

## 3. 콘솔 확인 체크리스트
- [ ] CloudFormation → gov 스택 0개
- [ ] AgentCore → Gateways / Harnesses / Registry records 0개
- [ ] (Track 2 했으면) Okta 콘솔에서 워크샵 앱 수동 삭제

## 완료
모든 리소스가 정리됐습니다. 수고하셨습니다.
