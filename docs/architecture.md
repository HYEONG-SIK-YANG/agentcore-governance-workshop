# 아키텍처 — 3평면 엔터프라이즈 거버넌스

> Amazon Bedrock AgentCore의 네이티브 기능만으로 Agent, MCP, Tool을 중앙집중 통제하는 거버넌스 플랫폼 구조를 학습합니다.

---

## 0. 핵심 질문 — 왜 3평면인가?

기업의 AI 거버넌스 요구를 세 개의 독립적 책임으로 나눴습니다.

| 평면 | 한 줄 책임 | "이 평면이 없으면?" |
|---|---|---|
| 🟢 **Enforcement** | 권한경계 격리 + tool 인가 | → Agent가 아무 데이터나 건드림 (기업 리스크) |
| 🟡 **Governance** | 등록·승인·소유·평가 | → 검증 없는 Agent/Tool이 막 붙음 (섀도 AI) |
| 🔴 **Control** | 오케스트레이션 (권한 없음) | → 여러 경계 아우르는 질문 불가 (사용성 저하) |

**3평면 분리 = 보안(차단)·거버넌스(승인)·편의(통합)를 겹치지 않게 구현.** "Platform Agent가 뭔가 차단한다"거나 "Registry 등록=자동 차단" 같은 혼선을 막습니다.

---

## 1. 전체 구조 (다이어그램)

```mermaid
graph TB
    User([학습자])

    subgraph CP["🔴 CONTROL PLANE — 오케스트레이션"]
        PA["gov_platform_agent<br/>(AgentCore Runtime)<br/>tool 없음·권한 없음<br/>intent 분석 → 경계 선택 → 결과 통합"]
        A2A["A2A (consultation-only)<br/>다른 harness에 정보 요청만"]
    end

    subgraph EP["🟢 ENFORCEMENT PLANE — 권한경계 격리"]
        direction TB
        H1["gov_engineering_harness<br/>(IAM role: gov-engineering-role)"]
        H2["gov_financial_harness<br/>(IAM role: gov-financial-role)"]
        GW["gov-shared-gateway<br/>(AWS_IAM inbound)"]
        Cedar["gov_policy_engine (Cedar)<br/>default-deny + forbid-wins"]
        T1["org_search<br/>(전 경계 permit)"]
        T2["cost_report<br/>(financial만 permit)"]
        
        H1 & H2 -->|"SigV4 outbound"| GW
        GW --> Cedar
        Cedar --> T1 & T2
    end

    subgraph GP["🟡 GOVERNANCE PLANE — 카탈로그·라이프사이클"]
        direction LR
        REG["gov-registry"]
        STATUS["승인 워크플로<br/>DRAFT → APPROVED"]
        OWNER["소유·평가 게이트<br/>(owner + Evaluation PASS)"]
        REG --> STATUS --> OWNER
    end

    subgraph OBS["⚙️ OPERATIONS — 관측"]
        CW["CloudWatch Metrics<br/>(Allow/DenyDecisions)"]
        TRAIL["CloudTrail<br/>(who·tool·result)"]
    end

    User --> PA
    PA -->|"InvokeHarness"| H1 & H2
    PA -.-> A2A
    GP -.->|"등록≠연결<br/>승인=discovery, 차단=Cedar"| EP
    EP --> OBS
    GP --> OBS

    style CP fill:#ffebee
    style EP fill:#e8f5e9
    style GP fill:#fff8e1
    style OBS fill:#f3e5f5
```

---

## 2. 평면별 책임과 리소스

### 2.1 🟢 Enforcement Plane — 권한경계 격리 (Lab 2)

| 항목 | 설명 | 워크샵 체험 |
|---|---|---|
| **harness 분리** | 권한경계마다 전용 harness + IAM 역할 (security / engineering / financial) | Lab 2: engineering → cost_report DENY |
| **Gateway (AWS_IAM)** | SigV4 inbound. harness 실행 역할이 곧 principal | Lab 2: Cedar IamEntity 판정 |
| **Cedar Policy** | default-deny + forbid-wins. `action == Tool` 단위 allow/deny | Lab 2: cost_forbid_non_financial |
| **하드캡 (폭주 차단)** | maxIterations / maxTokens / timeoutSeconds 네이티브 상한 | harness 설정값 (maxIterations 등) |

**핵심 원리**: "Agent를 믿지 않는다. Policy가 판단한다." Agent가 자율적으로 tool을 선택해도, Gateway + Cedar가 권한경계별로 허용 여부를 결정론적으로 판정합니다.

### 2.2 🟡 Governance Plane — 카탈로그·라이프사이클 (Lab 3·5)

| 항목 | 설명 | 워크샵 체험 |
|---|---|---|
| **Registry (카탈로그)** | Agent / MCP / Agent Skills를 중앙 등록 (인벤토리 단일 진실) | Lab 3: MCP record 등록 |
| **승인 워크플로** | DRAFT → PENDING_APPROVAL → APPROVED/REJECTED (consumer는 APPROVED만 검색) | Lab 3: 승인 전후 상태 차이 |
| **소유자 필수 (G2)** | owner 없으면 승인 거부 | Lab 3: owner 없는 record REJECTED |
| **Evaluation 게이트 (G3)** | 안전·품질 평가 PASS해야 승인 | Lab 3: 평가기록 없는 신규 agent REJECTED |
| **동기화·kill switch** | 승인 → Gateway target + Cedar permit 자동 생성, 폐기 시 즉시 차단 | Lab 5: 등록≠연결 6단계 |

**핵심 원리**: Registry는 **카탈로그(인벤토리)이지 런타임 라우터가 아니다.** "이 회사가 가진 모든 Agent/MCP의 명부"를 한 곳에 모으고, 승인·소유·검증을 거버넌스합니다. **단, 등록 ≠ 연결** — 승인돼도 Gateway target + Cedar 정책이 없으면 실제 호출 불가.

### 2.3 🔴 Control Plane — 오케스트레이션 (Lab 6)

| 항목 | 설명 | 워크샵 체험 |
|---|---|---|
| **Platform Agent** | 여러 경계를 아우르는 질문 해결 (오케스트레이션만, 권한 0) | Lab 6: "왜 EKS 비용이 늘었어?" → financial + engineering harness 통합 |
| **A2A (consultation-only)** | 다른 harness에 정보 요청만, 직접 tool 실행·권한 위임 금지 | Lab 6: IAM 정책으로 CallTool 권한 0 증명 |

**핵심 원리**: Platform Agent는 "super agent"가 아닙니다. tool 없음·권한 없음. 하위 harness에 "물어볼" 수만 있고, 하위가 권한경계 안에서 tool을 실행한 결과를 받아 통합만 합니다.

---

## 3. 데이터 흐름 — 핵심 시나리오

### 3.1 경계 밖 tool 차단 (Lab 2 — D2 시나리오)

```mermaid
sequenceDiagram
    actor User as engineering 사용자
    participant H as gov_engineering_harness<br/>(IAM: gov-engineering-role)
    participant GW as gov-shared-gateway<br/>(AWS_IAM)
    participant Cedar as gov_policy_engine
    participant Tool as cost_report (mock)

    User->>H: "cost report 뽑아줘"
    H->>GW: tools/call(cost_report)<br/>(SigV4: principal=gov-engineering-role)
    GW->>Cedar: AuthorizeAction<br/>(principal.id, action, resource)
    Cedar->>Cedar: principal == "gov-financial-role"? ✗
    Cedar-->>GW: DENY (gov_cost_forbid_non_financial)
    GW-->>H: 403 Forbidden
    Note over Cedar: CloudWatch 메트릭<br/>DenyDecisions[gov_cost_forbid_non_financial]=1.0

    Note over User,Tool: financial harness로 같은 요청 시 → ALLOW + 실제 리포트 반환
```

**워크샵 체험**: Lab 2에서 `engineering` harness는 `org_search` 성공, `cost_report` 거부를 직접 실행하고, CloudWatch 콘솔에서 DenyDecisions 메트릭을 확인합니다.

### 3.2 Platform 오케스트레이션 (Lab 6 — I1/I2 시나리오)

```mermaid
sequenceDiagram
    actor User
    participant PA as gov_platform_agent<br/>(권한 없음)
    participant HF as financial harness
    participant HE as engineering harness

    User->>PA: "왜 EKS 비용이 늘었어?"
    PA->>PA: intent 분석<br/>→ financial + engineering 필요
    PA->>HF: InvokeHarness<br/>("비용 데이터 줘")
    HF-->>PA: (cost 리포트)
    PA->>HE: InvokeHarness<br/>("EKS 변화 있었나")
    HE-->>PA: (org_search 결과)
    PA->>PA: 결과 통합
    PA-->>User: "노드 증가(eng) + 비용 증가(fin) 상관"

    Note over PA: IAM 정책: InvokeHarness만 허용<br/>CallTool/InvokeGateway 권한 0<br/>→ 직접 tool 실행 불가
```

**워크샵 체험**: Lab 6에서 Platform Agent의 IAM 정책을 검사하고, 멀티 경계 질문 통합 응답을 확인합니다.

---

## 4. 워크샵 Lab과의 연결 (전체 맵)

| Lab | 평면 | 체험 항목 | 증명하는 원리 |
|---|---|---|---|
| [Lab 1: 배포](../workshop/track1-handson/lab1-deploy.md) | 전체 | CDK 스택 7개 배포 (harness·Gateway·Registry 등) | 3평면 구조 살림 |
| [Lab 2: 경계 차단](../workshop/track1-handson/lab2-boundary-deny.md) | 🟢 Enf | engineering → cost_report DENY / financial ALLOW | "Policy가 판단한다" |
| [Lab 3: 승인 게이트](../workshop/track1-handson/lab3-approval-gate.md) | 🟡 Gov | owner 없음 거부 / Eval FAIL → REJECTED | Governance 승인 게이트 |
| [Lab 4: 관측·평가](../workshop/track1-handson/lab4-observability-eval.md) | ⚙️ Ops | CloudWatch DenyDecisions + Evaluation 채점 | "무슨 일이 있었나 / 계속 믿을 만한가" |
| [Lab 5: 동기화·kill switch](../workshop/track1-handson/lab5-sync-killswitch.md) | 🟡→🟢 | 등록≠연결 6단계 (승인→동기화→폐기 차단) | "등록 ≠ 연결" |
| [Lab 6: 오케스트레이션](../workshop/track1-handson/lab6-orchestration.md) | 🔴 Ctrl | Platform Agent (멀티 경계 통합 + 권한 0) | "Control은 권한 없음" |

---

## 5. 배포된 AWS 리소스 (CDK 스택 7개)

`infra/bin/gov.ts` 가 배포하는 스택은 정확히 7개다.

| 스택 | 평면 | 리소스 | 설명 |
|---|---|---|---|
| `GovToolsStack` | 🟢 Enf | Lambda (mock tool) | org_search / cost_report / audit_report mock 구현 |
| `GovPolicyEngineStack` | 🟢 Enf | Cedar PolicyEngine | default-deny + forbid-wins 정책엔진(ENFORCE) |
| `GovGatewayStack` | 🟢 Enf | Gateway(AWS_IAM) · 경계 harness 3개 · IAM role | 공유 Gateway + security/engineering/financial harness |
| `GovPolicyStack` | 🟢 Enf | Cedar IamEntity 정책 3개 | tool 호출 permit/forbid 판정 정책 |
| `GovRegistryStack` | 🟡 Gov | Registry | 카탈로그 (Agent/MCP/Skill 등록) |
| `GovControlStack` | 🔴 Ctrl | gov-platform-role(InvokeHarness only) · 배포 버킷 | Platform Agent shell (Runtime 자체는 Lab 6에서 스크립트로 배포) |
| `GovOpsStack` | ⚙️ Ops | 통지 · 이상 감지 | 배포 후 관측·운영 보조 |

> Control plane 의 `gov_platform_agent` Runtime 은 CDK 가 아니라 `scripts/deploy_platform_runtime.py`
> 로 배포한다(arm64 wheel 직접 패키징). `GovControlStack` 은 그 실행 역할과 배포 버킷만 만든다.

**워크샵 환경**: 모든 리소스는 `<YOUR_ACCOUNT_ID>` 계정의 `us-east-1` 리전에 배포됩니다. 민감한 ID·ARN은 Lab 문서에서 CloudFormation Outputs으로 참조하도록 안내합니다.

---

## 6. 핵심 설계 원칙 (1차 출처 기반)

1. **격리는 인증 레이어, 통제는 정책 레이어** — harness 분리로 입구 격리, Cedar로 tool 통제. 두 레이어 독립.
2. **default-deny + forbid-wins** — 명시 permit 없으면 거부. forbid는 항상 우선.
3. **Registry 등록 ≠ 런타임 통제** — 등록·승인은 카탈로그, 차단은 Gateway+Cedar. 3겹(등록+target+Cedar)으로 우회 불가.
4. **microVM 세션 격리는 자동** — 세션당 Firecracker. cross-tenant 간섭 자연 차단.
5. **시나리오가 메커니즘을 가른다** — 모델(RBAC/ABAC)을 먼저 정하지 않고 평면 목적에 최적 네이티브 선택.

---

## 7. 확장 (Track 2 — 선택)

**Track 1은 Agent 신원 기반 거버넌스 (코어)** — SigV4 / IAM / Cedar IamEntity.

**Track 2는 사용자 신원 확장** — Okta OAuth + OBO token-exchange로 "시킨 사람의 권한경계 자격"까지 판정 (D3 user-level Confused Deputy 시나리오). Gateway를 CUSTOM_JWT로 전환하고 Cedar principal이 `OAuthUser`가 됩니다.

Track 1만 해도 거버넌스 핵심을 전부 체험합니다.

---

## 다음 단계

- [개념 정리](concepts.md) — 왜 이 구조인지 핵심 원칙 학습
- [Lab 1: 배포](../workshop/track1-handson/lab1-deploy.md) — 실제 리소스 배포 시작
- [Track 0: 개요](../workshop/track0-overview/) — C레벨 / 의사결정자용 "왜 필요한가" 요약
