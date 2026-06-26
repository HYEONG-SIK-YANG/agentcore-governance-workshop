# Track 2 — 고급(선택): 사용자 신원 기반 통제

> 대상: 신원·위임 심화 관심자. **외부 IdP(Okta) 사전 셋업 필요.**

## 왜 별도 트랙인가
Track 1(agent 신원, IamEntity)은 자동 배포된다. 하지만 **사용자 신원**(OAuthUser) 기반
통제(D3/OBO)는 외부 IdP 발급 JWT 가 필요하고, IdP 는 자동 프로비저닝이 안 돼
참가자가 직접 셋업해야 한다. 그래서 선택 트랙으로 분리했다.

## 두 시나리오
| | D3 — user-level Confused Deputy | D4·H3 — OBO 위임 |
|---|---|---|
| 질문 | "재무팀 사람이 엔지니어링 agent 로 EKS 재시작?" | "사용자 권한이 agent 로 통째로 새나?" |
| 통제 | 사용자 boundary 자격을 Cedar(OAuthUser) 판정 | token-exchange 로 scope 축소 위임 |
| 결과 | alice(재무)→DENY / bob(엔지)→ALLOW | sub 유지 + 최소 scope |

## 왜 Okta 인가 — Cognito 대안 분석
사용자 신원 트랙은 Okta 를 쓴다. "Cognito 로 대체 가능한가?"는 흔한 질문이라
별도 분석을 정리했다 → [cognito-analysis.md](cognito-analysis.md).
요약: **D3 는 Cognito 로 가능(오히려 우월), OBO 는 Cognito 불가**(토큰 엔드포인트가
RFC 8693/7523 grant 미지원). 이 자체가 "AgentCore OOTB OBO 가 IdP 를 가린다"는 교육 포인트.

## 사전 준비 (Okta) — 단계별 가이드

외부 IdP(Okta)는 CDK로 자동 프로비저닝되지 않아 콘솔에서 직접 셋업해야 한다.
D3 claim 설정부터 OBO 콜백 URL 등록까지, **우리가 실제 부딪힌 함정과 함께** 단계별로
정리했다 → **[okta-setup.md](okta-setup.md)**

핵심 함정 미리보기 (상세는 위 가이드):
1. claim은 **Access Token**에 (id_token 아님)
2. 배열 claim(`groups`)은 `tools/call` 인가에서 값 비교 실패 → **단일 문자열** `boundary`로
   (`Arrays.toCsvString(Groups.startsWith("OKTA","gov-",100))`, 첫 인자 `"OKTA"`)
3. AgentCore 자동 OBO가 Okta와 비호환 → Auth0/Entra 정석, 워크샵은 직접 exchange로 입증

배선: `scripts/deploy_user_gateway_d3.py` (Okta issuer/audience 를 본인 값으로 채운 뒤 실행).

> 이 트랙은 "메커니즘 이해"가 목표다. 상세 실행은 본인 Okta 환경에 따라 달라진다.
