# 핵심 개념 — 왜 이 구조로 통제하는가

> "Agent를 믿지 않는다. Policy가 판단한다." 원칙을 실제 AgentCore 기능에 매핑한 개념 정리.

---

## 1. 거버넌스 10대 원칙 (워크샵 Lab별 체험)

### 원칙 1: Agent를 믿지 않는다 / Policy가 판단한다

**의미**: Agent가 자율적으로 tool을 선택하더라도, 실제 실행 여부는 **정책 엔진(Cedar)**이 판정합니다.

**AgentCore 구현**:
- Gateway + Cedar가 tool 호출 시점에 `AuthorizeAction` 호출
- Agent가 "비용 리포트를 꺼내 보겠다"고 시도해도, principal이 `gov-engineering-role`이면 → Cedar가 DENY

**워크샵 체험**: Lab 2에서 engineering harness가 cost_report 호출 시도 → 거부당함을 직접 확인

---

### 원칙 2: Tool 접근 시점 인가 (런타임 게이트)

**의미**: Agent가 tool 목록을 받을 때(`tools/list`) + 실제 호출할 때(`tools/call`) 각각 정책 판정.

**AgentCore 구현**:
- `tools/list`: Cedar가 DENY인 tool은 Agent에게 아예 안 보임 (우회 차단)
- `tools/call`: 호출 시도 시 principal·context 전체로 최종 판정

**워크샵 체험**: Lab 2에서 engineering harness는 `cost_report`를 list에서도 안 보고, 직접 호출해도 거부

---

### 원칙 3: Harness가 권한경계다

**의미**: 권한경계(security / engineering / financial)마다 전용 harness + 전용 IAM 역할. Agent 신원이 곧 격리 단위.

**AgentCore 구현**:
- `gov_engineering_harness` → IAM 실행 역할 `gov-engineering-role`
- `gov_financial_harness` → IAM 실행 역할 `gov-financial-role`
- 각 harness는 독립 microVM (세션당 Firecracker) + IAM 권한 영역

**왜 부서명이 아닌가**: 사람은 부서를 자주 옮기지만, **권한경계(재무 데이터 접근 가능 여부)는 안정적**. Alice가 재무→엔지니어링 이동 시, 자격(claim/group)만 재배정하면 정책은 불변.

**워크샵 체험**: Lab 2에서 같은 tool 요청이 harness에 따라 ALLOW / DENY로 갈림

---

### 원칙 4: Registry는 카탈로그다 (등록 ≠ 연결)

**의미**: Registry는 "우리 회사에 어떤 Agent/MCP/Skill이 있나" 명부(인벤토리). 런타임 라우터가 아님.

**AgentCore 구현**:
- `descriptor_type=Agent/MCP/Agent Skills/Custom` 카드를 중앙 등록
- 승인(APPROVED)돼도 **Gateway target + Cedar 정책이 없으면 호출 불가**
- 실제 차단·허용은 Enforcement Plane (Gateway + Cedar)

**흔한 오해**: "Registry에 승인했으니 자동으로 통제된다" ✗ → 등록·승인=discovery 단계, 차단·허용=런타임 강제 단계 (별개)

**워크샵 체험**: Lab 4에서 Registry 등록·승인 후, Gateway/Cedar가 실제 인가 판정

---

### 원칙 5: Platform은 오케스트레이션만 (권한 0)

**의미**: 여러 경계를 아우르는 질문을 Platform Agent가 해결하되, **직접 tool 실행·권한 위임 금지**.

**AgentCore 구현**:
- Platform Agent는 AgentCore Runtime 컨테이너
- IAM 정책: `InvokeHarness`만 허용, `CallTool` / `InvokeGateway` 권한 0
- 하위 harness에 "정보 요청(consultation)"만 가능

**워크샵 체험**: Lab 6에서 Platform Agent IAM 정책 검사 + 멀티 경계 통합 응답 확인

---

### 원칙 6: 폭주는 하드캡으로 (네이티브 상한)

**의미**: Agent가 무한 루프·과도 호출로 비용 폭증할 가능성을 하드웨어 레벨 상한으로 차단.

**AgentCore 구현**:
- harness 생성 시 `maxIterations` / `maxTokens` / `timeoutSeconds` 설정
- 초과 시 세션 자동 중단, 별도 감시 인프라 불필요

**워크샵 체험**: Lab 3에서 `maxIterations=5`를 초과하는 agent → `max_iterations_exceeded` 오류로 자동 중단

---

### 원칙 7: Ownership 필수 (소유 없으면 운영 불가)

**의미**: Agent/MCP/Skill은 "코드"가 아니라 "운영 자산". 소유자 없으면 등록 거부.

**AgentCore 구현**:
- Registry record에 `owner` 필수 (팀 또는 개인 식별자)
- 승인 워크플로에서 owner 없음 → DRAFT 단계 탈출 불가

**워크샵 체험**: Lab 4에서 owner 없는 record 승인 시도 → 거부당함

---

### 원칙 8: Evaluation이 시간축 경계 (한 번 승인 = 영구 신뢰 함정 방지)

**의미**: Cedar가 *공간적* 경계(이 호출 허용?)라면, Evaluation은 *시간적* 경계(여전히 믿을 만한가?).

**AgentCore 구현** (3시점):
1. **입구 게이트**: Registry 승인 시 Evaluation PASS 필수 (BatchEvaluation)
2. **이력 증빙**: 과거 평가 세션 영속 보관 (감사 추적)
3. **지속 감시**: 운영 트래픽 샘플 평가 (OnlineEvaluationConfig, 향후 확장)

**워크샵 체험**: Lab 4에서 저품질 agent (correctness 낮음) → REJECTED로 거부

---

### 원칙 9: 관측은 네이티브 (별도 인프라 불필요)

**의미**: "누가·언제·어떤 tool·허용 여부"를 CloudWatch / CloudTrail로 자동 캡처.

**AgentCore 구현**:
- CloudWatch Metrics: `Allow/DenyDecisions` (dimension: ToolName, Policy, Mode)
- CloudTrail data event: Gateway tool 호출 기록 (who, tool, result)
- 네이티브라 별도 Datadog·Splunk 불필요 (물론 연결 가능)

**워크샵 체험**: Lab 5에서 CloudWatch 콘솔 → GenAI 섹션 → DenyDecisions 메트릭 확인, CloudTrail에서 tool 호출 추적

---

### 원칙 10: A2A = Consultation (위임 금지)

**의미**: Agent끼리 정보 교환은 허용, 권한 위임은 금지.

**AgentCore 구현**:
- Platform Agent → engineering harness: "최근 노드 증가 있었어?" ⭕ (정보 요청)
- Platform Agent → engineering harness: "EKS 재시작해줘" ❌ (권한 위임)
- IAM 정책으로 강제: Platform Agent는 `CallTool` 불가

**워크샵 체험**: Lab 6에서 Platform Agent가 하위 harness에 "물어볼" 수만 있음

---

## 2. 용어 정리 (핵심 워크샵 용어)

### 권한경계 (Permission Boundary)

**정의**: "어떤 권한 영역에 속하는가"의 단위. 부서명이 아니라 **권한의 경계선**.

**예시**:
- `security` 경계: Security Hub · GuardDuty · IAM 도구 접근 가능
- `engineering` 경계: EKS · CloudWatch · GitHub 도구 접근 가능
- `financial` 경계: Cost Explorer · CUR · 재무 ERP 도구 접근 가능

**워크샵**: 3개 경계(security / engineering / financial) 중심으로 시나리오 구성

---

### Cedar Policy Engine

**정의**: AWS의 결정론적 정책 언어. "principal이 resource에 대해 action을 하려는가" 판정.

**AgentCore 통합**:
- Gateway가 tool 호출 시점에 Cedar 정책 엔진 호출
- `principal`: harness IAM 역할 (`IamEntity`) 또는 사용자 JWT (`OAuthUser`, Track 2)
- `action`: `Tool::<tool_name>` (예: `Tool::cost_report`)
- `resource`: Gateway ARN

**워크샵**: Lab 2에서 `gov_cost_forbid_non_financial` 정책 = engineering principal → cost_report DENY

---

### IamEntity (Cedar principal)

**정의**: Cedar 정책의 principal 타입 중 하나. IAM 역할 ARN을 직접 신원으로 사용.

**워크샵 사용**:
- Gateway inbound: `AWS_IAM` (SigV4)
- harness 실행 역할 ARN이 곧 Cedar `principal.id`
- 예: `principal.id like ".../gov-financial-role"` → financial harness만 ALLOW

**vs OAuthUser**: Track 1은 IamEntity (Agent 신원), Track 2는 OAuthUser (사용자 신원)

---

### OBO (On-Behalf-Of) — Track 2만

**정의**: RFC 8693 token-exchange. 사용자 원본 JWT를 하위 scope로 축소 위임.

**왜 필요**: "Alice가 시킨 agent"가 외부 SaaS까지 Alice 신원으로 접근 + 최소 권한만.

**워크샵**: Track 1은 OBO 불필요 (Agent 신원만으로 충분), Track 2에서 Okta 연동으로 체험

---

### Confused Deputy (두 레벨)

**정의**: 신뢰받는 중간자(Agent)가 악용당해 비정상 권한 행사.

1. **Agent-level Confused Deputy (D2, Lab 2)**: engineering agent가 financial tool 호출 시도 → Cedar가 agent 신원으로 거부
2. **User-level Confused Deputy (D3, Track 2)**: 재무 직원 Alice가 engineering agent를 시켜 EKS 재시작 시도 → Cedar가 사용자 자격으로 거부

**워크샵**: Lab 2가 D2 (Track 1), Track 2가 D3 (사용자 신원 확장)

---

### Registry (AgentCore Registry)

**정의**: Agent / MCP / Agent Skills / Custom 리소스를 중앙 등록하는 카탈로그.

**핵심 기능**:
- 등록 (descriptor_type별)
- 승인 워크플로 (DRAFT → PENDING_APPROVAL → APPROVED)
- 시맨틱 검색 (자연어로 "cloud cost" → finops agent 1위)
- Sync (Git/S3 source와 동기화)

**워크샵**: Lab 4에서 MCP 등록·승인·검색 체험

---

### harness vs Runtime

**harness**: 권한경계 격리용. tool을 가진 Agent 실행 컨테이너 (Lab 1~5).

**Runtime**: A2A 오케스트레이션용. tool 없음, 하위 harness/runtime 호출만 (Lab 6 Platform Agent).

**차이**: harness는 tool 실행, Runtime은 오케스트레이션만 (권한 0)

---

### Gateway (AgentCore Gateway)

**정의**: Agent → tool 호출의 유일 접점. inbound 인증 + Policy 판정 + tool 라우팅.

**inbound 방식**:
- `AWS_IAM` (SigV4): Track 1, Agent 신원 (IamEntity)
- `CUSTOM_JWT`: Track 2, 사용자 신원 (OAuthUser + Okta)

**워크샵**: Lab 2에서 Gateway가 Cedar 호출 → DENY 메트릭 발행 확인

---

## 3. 흔한 오해 교정

| 오해 | 실제 | 증명 위치 |
|---|---|---|
| "Registry에 승인했으니 자동으로 통제된다" | Registry는 카탈로그. 차단·허용은 Gateway+Cedar | Lab 4 |
| "Platform Agent가 뭔가 차단한다" | Platform은 권한 0, 오케스트레이션만. 차단은 Enforcement | Lab 6 |
| "`allowedTools`로 tool을 막을 수 있다" | `allowedTools`는 LLM 선택 스코핑일 뿐, 우회 가능. 결정 통제=IAM+Gateway+Cedar | [concepts] 원칙 |
| "Agent 하나에 모든 권한 주면 편하다" | Agent 폭주·조합 리스크. 권한경계 분리가 핵심 | Lab 2~3 |
| "RBAC만으로 충분하다" | Agent는 자율·조합·고속 반복. 시점 인가+하드캡+지속 평가 필요 | 전체 |

---

## 4. 워크샵 시나리오 코드 맵

| 시나리오 코드 | 기업 문제 | Lab | 평면 |
|---|---|---|---|
| **D2** | Agent가 아무 데이터나 건드릴까 | Lab 2 | 🟢 Enf |
| **H1** | Agent 폭주(비용 폭발) | Lab 3 | 🟢 Enf |
| **G2** | 소유자 없는 agent 운영 | Lab 4 | 🟡 Gov |
| **G3** | Agent가 계속 믿을 만한가 | Lab 4 | 🟡 Gov |
| **F1** | 무슨 일이 있었나 (감사) | Lab 5 | ⚙️ Ops |
| **I1·I2** | 여러 경계 아우르는 질문 | Lab 6 | 🔴 Ctrl |
| **D3** | User-level Confused Deputy | Track 2 | 🟢 Enf |

---

## 5. 다음 단계

- [아키텍처](architecture.md) — 3평면 구조와 데이터 흐름 다이어그램
- [Lab 1: 배포](../workshop/track1-handson/lab1-deploy.md) — 실제 리소스 배포 시작
- [Track 0: 개요](../workshop/track0-overview/) — C레벨 / 의사결정자용 "왜 필요한가" 요약
