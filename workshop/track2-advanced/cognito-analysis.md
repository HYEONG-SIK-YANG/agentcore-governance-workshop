# Cognito 대안 분석 — 사용자 신원 통제 시나리오

## 질문
워크샵의 사용자 신원 기반 통제 시나리오(D3: user-level Confused Deputy / D4·H3: OBO 위임)를
Okta 대신 **Amazon Cognito**로 자동 프로비저닝할 수 있는가?

## 요약 결론

| 시나리오 | Cognito 가능 여부 | 이유 |
|---|---|---|
| **D3 — 사용자 권한경계** | ✅ 가능 (Okta보다 우월) | Pre-Token-Generation Lambda로 단일 문자열 claim 직접 발급 |
| **D4/H3 — OBO 위임** | ❌ 불가 | 토큰 엔드포인트가 RFC 8693/7523 grant 미지원 |
| **워크샵 자동 배포** | ✅ D3만 가능 | CDK로 User Pool/Lambda/그룹/사용자 완전 자동화 |

---

## 1. D3 시나리오 — 사용자 권한경계 판정

### 질문
재무팀 alice가 엔지니어링 harness를 호출할 때, Gateway가 alice의 `boundary` claim을
Cedar policy에서 판정해 DENY할 수 있나?

### Cognito 해법: ✅ 가능 (Okta보다 우월)

#### 메커니즘
Cognito **Pre-Token-Generation Lambda trigger**가 ID token / access token 발급 직전에
claim을 add/modify할 수 있다.

```python
# Lambda trigger 예시
def lambda_handler(event, context):
    # 사용자가 속한 그룹 목록
    groups = event['request']['groupConfiguration']['groupsToOverride']
    
    # boundary claim 생성 (단일 문자열)
    # 예: "gov-engineering" 또는 "gov-financial"
    boundary = next((g for g in groups if g.startswith('gov-')), None)
    
    # ID token에 claim 추가
    event['response']['claimsOverrideDetails'] = {
        'claimsToAddOrOverride': {
            'boundary': boundary  # 단일 문자열
        }
    }
    return event
```

**출처**: [Pre token generation Lambda trigger - Amazon Cognito User Pools](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html)

#### Okta 대비 우월성
- **Okta**: 그룹이 기본적으로 배열(`["gov-engineering", "other-group"]`)로 발급 →
  AgentCore Cedar는 배열 claim의 값 비교가 실패(hasTag만 동작) →
  `Arrays.toCsvString()` 같은 우회로 CSV 문자열 변환 필요.
- **Cognito**: Lambda에서 **직접 단일 문자열**(`"gov-engineering"`)로 작성 가능 →
  Cedar `principal.getTag("boundary") == "gov-engineering"` 정석 패턴 그대로 사용.

#### AgentCore Gateway 호환: ✅
AgentCore inbound JWT authorizer는 IdP 비종속. OIDC discovery URL만 제공하면 된다.

```typescript
// CDK 예시
const authorizer = new CustomJWTAuthorizer(this, 'CognitoAuth', {
  discoveryUrl: `https://cognito-idp.${region}.amazonaws.com/${userPoolId}/.well-known/openid-configuration`,
  audience: userPoolClient.userPoolClientId,
});
```

**출처**: [Inbound JWT authorizer - Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/inbound-jwt-authorizer.html)

Cognito discovery URL은 커스텀 도메인 없이도 기본 제공된다.

#### 워크샵 자동 배포: ✅
CDK로 완전 자동화 가능:
1. User Pool + App Client 생성
2. Pre-Token-Generation Lambda + trigger 연결 (`userPool.addTrigger()` 네이티브)
3. 그룹 생성 (`CfnUserPoolGroup`)
4. 사용자 생성 + 그룹 배정 (Custom Resource로 `AdminCreateUser` / `AdminAddUserToGroup` 호출)

Okta의 콘솔 수동 셋업 마찰을 완전히 제거한다.

#### 주의 사항
- **access token**까지 커스터마이즈하려면:
  - 트리거 이벤트 버전 **V2_0** 필요
  - User Pool 피처 플랜 **Essentials** 또는 **Plus** (시간당 과금)
- **ID token**만 사용하면:
  - 버전 **V1_0** / 피처 플랜 **Lite** (무료 티어)로 충분
  - Gateway는 ID token으로도 동작

**출처**: [Customizing user pool attributes - Amazon Cognito](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-settings-attributes.html)

---

## 2. D4/H3 시나리오 — OBO 위임 (On-Behalf-Of)

### 질문
사용자 토큰을 agent가 그대로 들고 AWS API를 호출하면 권한이 통째로 새는데,
**scope를 축소한 위임 토큰**(sub는 유지)으로 교환할 수 있나?

### Cognito 해법: ❌ 불가 (구조적 차단)

#### 필요 메커니즘
AgentCore OOTB OBO는 IdP의 **token endpoint**에 아래 grant 중 하나를 요청한다:

1. **RFC 8693** — Token Exchange
   ```http
   POST /token
   grant_type=urn:ietf:params:oauth:grant-type:token-exchange
   subject_token=<original_token>
   scope=<narrow_scope>
   ```

2. **RFC 7523** — JWT Bearer
   ```http
   POST /token
   grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer
   assertion=<jwt>
   scope=<narrow_scope>
   ```

**출처**: [On-behalf-of token exchange - Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/on-behalf-of-token-exchange.html)

#### Cognito 토큰 엔드포인트 지원 grant
Cognito는 아래 3종만 지원한다:
- `authorization_code`
- `refresh_token`
- `client_credentials`

**token-exchange**도 **jwt-bearer**도 없다.

**출처**: [TOKEN Endpoint - Amazon Cognito User Pools](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html)

#### AgentCore OOTB OBO 지원 IdP 목록
공식 문서의 OBO provider 표에는 **Microsoft Entra ID**만 등재되어 있다.
Cognito는 목록에 없다.

**출처**: [On-behalf-of token exchange providers - Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/on-behalf-of-token-exchange.html#supported-providers)

#### 함의
- Okta는 token-exchange를 지원하지만 `token_type` 미호환으로 막혔던 것(워크샵에서 발견)과 달리,
- Cognito는 **grant 자체를 지원하지 않아** 더 근본적으로 차단된다.

---

## 3. 워크샵 설계 선택

### Cognito의 장점
- D3 시나리오: 자동 프로비저닝 가능 + 단일 문자열 claim 네이티브
- AWS 네이티브 서비스, 추가 외부 의존성 없음
- 워크샵 참가자의 "IdP 계정 만들기" 마찰 제거

### Cognito의 한계
- **OBO 불가** — D4/H3 시나리오 불가능
- 외부 IdP(Entra/Auth0) 또는 직접 구현한 token-exchange 데모가 필요

### 이 워크샵의 선택: Okta 유지

이 워크샵은 **D3(권한경계)와 D4/H3(OBO)의 일관성**을 위해 Okta를 사용한다.
두 시나리오를 하나의 IdP로 통합 설명하는 것이 학습 경로를 단순화한다.

그러나 **"OBO가 IdP를 가린다"는 사실 자체가 강력한 교육 포인트**다:
- D3만 필요하면 Cognito가 우월하다.
- OBO까지 필요하면 IdP 선택이 제약된다(Entra/Auth0 등).
- 실제 엔터프라이즈에서는 이미 사용 중인 IdP(Okta/Entra)에 맞춰 설계가 달라진다.

### 향후 확장 가능성
- Track 2A: Cognito + D3만 (자동 배포)
- Track 2B: Okta + D3 + OBO (수동 셋업)
- Track 2C: 직접 구현한 token-exchange 서버 + OBO

---

## 참고 문헌

1. [Pre token generation Lambda trigger - Amazon Cognito](https://docs.aws.amazon.com/cognito/latest/developerguide/user-pool-lambda-pre-token-generation.html)
2. [TOKEN Endpoint - Amazon Cognito User Pools](https://docs.aws.amazon.com/cognito/latest/developerguide/token-endpoint.html)
3. [Inbound JWT authorizer - Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/inbound-jwt-authorizer.html)
4. [On-behalf-of token exchange - Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/on-behalf-of-token-exchange.html)
5. [RFC 8693 - OAuth 2.0 Token Exchange](https://datatracker.ietf.org/doc/html/rfc8693)
6. [RFC 7523 - JSON Web Token (JWT) Profile for OAuth 2.0](https://datatracker.ietf.org/doc/html/rfc7523)
