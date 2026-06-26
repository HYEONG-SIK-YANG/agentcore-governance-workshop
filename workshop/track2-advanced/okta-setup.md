# Track 2 — Okta 사전 준비 가이드 (D3 + OBO)

> 사용자 신원 기반 통제(D3·OBO)는 외부 IdP가 발급한 JWT가 필요하다. IdP는 CDK로
> 자동 프로비저닝되지 않으므로 **이 셋업은 사람이 Okta 콘솔에서 직접** 해야 한다.
>
> 이 가이드는 "성공 절차서"가 아니라 **함정 안내서**다. 우리가 실제로 부딪힌 곳마다
> ⚠️ 박스를 달았다 — 그 함정들이 이 워크샵의 핵심 학습 포인트다.

---

## 0. 무엇을 셋업하나 — 두 시나리오, 두 설정

| | **D3** — user-level Confused Deputy | **OBO** — 권한 누출 방지 (D4·H3) |
|---|---|---|
| 질문 | "재무팀 사람이 엔지니어링 agent로 EKS 재시작?" | "사용자 권한이 agent로 통째로 새나?" |
| Okta 설정 | Authz Server **claim**(`boundary`) | OIDC 앱 **콜백 URL** + token-exchange |
| 통제 지점 | Cedar(OAuthUser)가 `boundary` 판정 | AgentCore Identity가 scope 축소 위임 |
| 난이도 | 보통 (claim 1개) | 높음 (자동연동이 Okta에서 막힘 → §3 함정) |

> D3만 할 거면 **Part 1**까지. OBO까지 볼 거면 **Part 2**.
> "왜 Cognito가 아니라 Okta인가"는 [cognito-analysis.md](cognito-analysis.md) 참고.

자리표시자 (본인 값으로 치환):
- `<YOUR_OKTA_ORG>` — Okta 테넌트 도메인 (예: `dev-12345.okta.com`)
- `<AUTH_SERVER_ID>` — Authorization Server ID
- `<AUDIENCE>` — authz server의 audience 값
- `<DEMO_PASSWORD>` — 데모 사용자 비밀번호

---

## Part 1 — D3 셋업 (사용자 권한경계 판정)

### 1. Okta 무료 org 가입
- https://developer.okta.com/signup/ → 무료 Integrator/Developer Edition.
- 가입 후 테넌트 도메인 확보: `https://<YOUR_OKTA_ORG>`.

### 2. OIDC 애플리케이션 생성
1. **Applications → Create App Integration**
2. 사인인 방식 = **OIDC - OpenID Connect**
3. 앱 타입 = **Web Application**
4. 이름 = `gov-user-inbound`
5. Grant type = **Authorization Code**
6. Sign-in redirect URIs: 일단 비워둠 (OBO를 할 경우 Part 2에서 등록)
7. Save → **client_id / client_secret 확보**

### 3. Authorization Server 생성
1. **Security → API → Add Authorization Server**
2. issuer URL 확보: `https://<YOUR_OKTA_ORG>/oauth2/<AUTH_SERVER_ID>`
3. **Access Policies** 탭: 정책 추가 (클라이언트/사용자에게 토큰 발급 허용)
4. audience 값 확인 → `<AUDIENCE>`
5. 디스커버리 URL = `https://<YOUR_OKTA_ORG>/oauth2/<AUTH_SERVER_ID>/.well-known/openid-configuration`
   → AgentCore Gateway `customJWTAuthorizer.discoveryUrl`에 사용.

### 4. 권한경계 그룹 생성
**Directory → Groups → Add group**. agent-level 권한경계와 **같은 축**(부서명 아님):

| Group name | 의미 |
|---|---|
| `gov-financial` | financial 권한경계 자격 |
| `gov-engineering` | engineering 권한경계 자격 |
| `gov-security` | (선택) security 권한경계 자격 |

### 5. 데모 사용자 2명 + 그룹 배정
**Directory → People → Add person** 로 2명 생성 후 각 그룹에 배정:

| User | Group |
|---|---|
| alice | `gov-financial` |
| bob | `gov-engineering` |

> D3 시나리오: alice(financial 자격)가 Engineering Agent로 EKS restart 시도 →
> engineering 자격 없으므로 **DENY**. bob(engineering 자격)는 **ALLOW**.

### 6. ★ `boundary` claim 매핑 (D3의 심장)
**Security → API → Authorization Servers → (본인 서버) → Claims 탭 → Add Claim**

| 필드 | 값 |
|---|---|
| Name | `boundary` |
| Include in token type | **Access Token** |
| Value type | **Expression** |
| Value | `Arrays.toCsvString(Groups.startsWith("OKTA", "gov-", 100))` |
| Include in | **Any scope** |

> ⚠️ **함정 1 — claim이 id_token에만 실림**
> Include in token type을 반드시 **Access Token**으로. AgentCore Gateway가 검증하는 건
> access token이다. id_token에만 실으면 게이트웨이가 `boundary`를 못 본다.

> ⚠️ **함정 2 — 배열 claim은 `tools/call` 인가에서 값 비교 불가 (★이 워크샵의 핵심 실측)**
> 직관적으로는 `Value type = Groups`로 `groups: ["gov-financial"]` 배열을 실으면 될 것 같다.
> 하지만 그러면 Cedar가 `tools/call` 인가에서 **`hasTag`만 성공하고 `==`/`like`/`.contains()`는
> 전부 DENY**가 된다. `tools/list`(가시성)에선 일부 통하지만 `tools/call`(full-context 인가)에선
> 값 연산이 실패한다.
> → **해결**: AgentCore Cedar tag는 **문자열 claim 전제**다. `Arrays.toCsvString(...)`로 그룹
> 배열을 **단일 CSV 문자열**(사용자당 권한경계 1개이므로 사실상 단일 값)로 만들어 발급한다.

> ⚠️ **함정 3 — Expression 첫 인자는 `"OKTA"`**
> `Groups.startsWith(...)`의 첫 인자를 `"USER_GROUP"`으로 두면 **빈 값**이 나온다.
> Okta org 그룹을 읽으려면 `"OKTA"`여야 한다. (Filter 방식 `Value type=Groups`를 쓸 때도
> 같은 함정 — 그룹명이 `gov-`로 시작하는지 재확인.)

### 7. 검증 — claim이 제대로 실렸나
배선 스크립트(`scripts/deploy_user_gateway_d3.py`)의 Okta issuer/audience를 본인 값으로
채운 뒤, 로그인 헬퍼로 토큰을 받아 claim을 확인한다:
```bash
python scripts/verify/v4_login_helper.py alice   # 브라우저 로그인 (pw: <DEMO_PASSWORD>)
python scripts/verify/v4_login_helper.py bob
python scripts/verify/v4_d3_claim_gate.py         # 토큰에 boundary claim 확인
```
- ✅ alice 토큰에 `boundary=gov-financial`, bob에 `boundary=gov-engineering` 보이면 OK.
- ❌ claim 없으면 §6 재점검 (특히 함정 1·3).

### 8. D3 실행
```bash
python scripts/verify/v4_d3_e2e.py
```
기대: alice → eks_restart **DENY** / bob → **ALLOW**. 같은 도구인데 시킨 사람의
권한경계 자격으로 갈린다 — user-level Confused Deputy 차단.

---

## Part 2 — OBO 셋업 (권한 누출 방지): "없을 때 vs 있을 때"

OBO(On-Behalf-Of)는 사용자를 대신해 agent가 외부 SaaS를 호출할 때, **사용자 권한을 통째로
넘기지 않고 딱 필요한 scope만 위임**하는 패턴이다.

### OBO 없을 때 vs 있을 때

| | **OBO 없음 (passthrough)** | **OBO 있음 (attenuation)** |
|---|---|---|
| 토큰 전달 | 사용자 전체 권한 JWT를 agent가 **통째로 보유** | token-exchange로 **좁은 scope만** |
| agent 탈취 시 | 사용자 **전권 누출** (모든 SaaS 접근) | 그 좁은 scope **밖은 못 건드림** |
| 사용자 신원 | 구분 안 됨 (agent가 곧 사용자) | `sub` 유지 → **누가 했는지 추적** |
| 한 줄 | "위험한 편의" | "zero-trust hop" |

> 핵심: 사람 권한이 agent로 새지 않게, 토큰을 통째로 주는 게 아니라 **이 작업에 필요한
> 최소 scope만 위임**한다. RFC 8693(token exchange)으로 actor=agent, subject=user를 분리.

### OBO 셋업 절차 (Okta)

1. **커스텀 scope 정의** — Authz Server → Scopes 탭에 다운스트림 전용 scope 추가 (예: `saas.read`).
2. **AWS credential provider 생성** — `create_oauth2_credential_provider(credentialProviderVendor=CustomOauth2, ... onBehalfOfTokenExchangeConfig)`.
   AWS가 **콜백 URL을 반환**한다: `https://bedrock-agentcore.<region>.amazonaws.com/identities/oauth2/callback/...`
3. **콜백 URL을 Okta 앱에 등록** — §2의 OIDC 앱 → Sign-in redirect URIs에 위 콜백 URL 추가.
   > ⚠️ **순서 주의**: Okta 앱 생성(redirect 비움) → AWS provider 생성 → 콜백 URL 받음 → Okta에 등록.
   > provider를 먼저 만들어야 콜백 URL이 나온다 (provider별 고유, CSRF 방지).
4. **scope 축소(H3)** — credential provider의 `actorTokenScopes`로 다운스트림 전용 좁은 scope만 요청.

### ⚠️ 함정 4 — AgentCore 자동 OBO 연동이 Okta에서 막힌다 (★솔직한 함정)

우리가 실제로 부딪힌 가장 큰 벽이다. 숨기지 않고 공유한다.

- **시도**: AgentCore Identity의 `GetResourceOauth2Token(ON_BEHALF_OF_TOKEN_EXCHANGE)` →
  AgentCore가 Okta에 RFC 8693 token-exchange를 보내 다운스트림 토큰을 받아오는 자동 연동.
- **결과**: **미성립.** Okta의 token-type(jwt ↔ access_token) 처리가 AgentCore의 요청과
  비호환이었다. AgentCore OOTB(out-of-the-box) OBO provider 표에는 Microsoft만 등재돼 있다.
- **그래서**:
  - **정석** = Auth0(Okta사, 공식 샘플 `auth0-multi-agent-obo` 존재) 또는 Microsoft Entra.
  - **이 워크샵** = OBO **메커니즘 자체**는 직접 token-exchange 호출로 입증하고, "자동 연동이
    IdP를 가린다"는 사실을 학습 포인트로 가져간다.
- **더 근본적인 대조**: Cognito는 token-exchange grant **자체를 미지원**(더 강한 차단).
  [cognito-analysis.md](cognito-analysis.md)에 RFC 출처와 함께 정리했다. → "OBO는 IdP를
  가린다"가 이 워크샵이 주는 가장 값진 교훈이다.

### OBO 실행
```bash
python scripts/verify/v4_obo_gate.py          # OBO 게이트 (직접 token-exchange)
python scripts/verify/v4_g4d_obo_exchange.py  # scope 축소 위임 입증
```
기대: alice → `sub=alice` 유지 + scope `[openid,profile,saas.read]` → `[saas.read]` 축소.
bob → `sub=bob` (사용자별 격리).

---

## 정리 (Track 2 종료 시)
Okta 앱·Authz Server는 Okta 콘솔에서 **수동 삭제**한다 (CDK가 만든 게 아니므로
`cleanup_all.py`가 못 지운다). AWS 쪽 JWT Gateway·credential provider는 `cdk destroy` +
`cleanup_all.py`로 정리된다. [Lab 99](../track1-handson/lab99-cleanup.md) 참고.

---

## 함정 요약 (한눈에)
| # | 함정 | 해결 |
|---|---|---|
| 1 | claim이 id_token에만 실림 | Include in token type = **Access Token** |
| 2 | 배열 claim은 `tools/call`에서 값 비교 불가 | `boundary`를 **단일 문자열**로 (`Arrays.toCsvString`) |
| 3 | Expression 첫 인자 `"USER_GROUP"` → 빈 값 | 첫 인자를 **`"OKTA"`**로 |
| 4 | AgentCore 자동 OBO가 Okta와 비호환 | Auth0/Entra가 정석, 워크샵은 직접 exchange로 입증 |
