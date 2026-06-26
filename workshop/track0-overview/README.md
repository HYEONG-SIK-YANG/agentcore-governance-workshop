# Track 0 — 개요: 왜 AI Agent 거버넌스인가

> 대상: C레벨 · 의사결정자 · SA. 실습 없이 "왜·무엇을·어떻게"를 이해하는 트랙 (15분).
> 발표 자료: 15장 다크 테마 제안 덱(`slides/gov-proposal.pptx`) — 별도 배포 (퍼블릭 리포에는 미포함).

---

## 0. 이 워크샵을 왜 만들었나

기업은 지금 AI Agent를 **여러 개** 배포하기 시작했다. 부서마다, 팀마다 agent를 만든다.
그런데 agent가 늘어나는 순간, 누구도 답하지 못하는 질문이 쏟아진다 — "누가 어떤 agent를
쓰지? 저 agent가 무슨 데이터를 건드리지? 검증은 됐나? 폭주하면? 사고 나면 추적은 되나?"

이것은 **새로운 종류의 통제 문제**다. 그리고 기존 IAM/RBAC로는 풀리지 않는다.
이 워크샵은 그 문제를 **Amazon Bedrock AgentCore의 네이티브 기능만으로** — 별도 거버넌스
솔루션을 구축하지 않고 — 어떻게 푸는지 실제로 배포하며 보여준다.

핵심 명제 한 줄:

> ## "Agent를 믿지 않는다. Policy가 판단한다."

Agent는 추론 엔진일 뿐, 권한 부여의 주체가 아니다. 권한은 **agent의 판단이 아니라 Policy가**,
**tool에 접근하는 바로 그 순간** 검사한다.

---

## 1. 기업의 Pain — "agent를 깔았더니 통제가 안 된다"

```mermaid
graph TB
    Start["기업이 AI agent를 여러 개 배포"]
    Start --> P1["① 누가 어떤 agent를<br/>쓰는지 모름"]
    Start --> P2["② agent가 무슨 tool로<br/>무슨 데이터를 건드리나"]
    Start --> P3["③ 검증·소유자 없는<br/>agent/tool이 막 붙음"]
    Start --> P4["④ agent가 폭주해<br/>비용이 터짐"]
    Start --> P5["⑤ 사람 권한이<br/>agent로 샌다"]
    Start --> P6["⑥ 무슨 일이 있었는지<br/>추적 안 됨"]
    P1 & P2 & P3 & P4 & P5 & P6 --> Root["❌ 기존 IAM/RBAC는 사람 중심<br/>= 자율적으로 움직이는 agent를 통제 못함"]
    style Start fill:#e8f0fe
    style Root fill:#ffcdd2
```

> **왜 RBAC로는 부족한가**: RBAC는 "사람이 한 번에 하나, 신중히" 쓴다고 가정한다.
> agent는 **자율적으로 수백 번, tool을 조합해, 사용자 권한을 그대로 들고** 쓴다.
> 그래서 새로운 거버넌스가 필요하다.

### 6대 통제불능 → 거버넌스의 답

| # | 통제불능 (CISO/플랫폼팀이 밤에 잠 못 자는 이유) | 거버넌스의 답 |
|---|---|---|
| ① | 누가 어떤 agent를 쓰는지 모른다 (Shadow AI) | Registry 중앙 카탈로그 |
| ② | agent가 아무 데이터나 건드릴까 두렵다 | Cedar 권한경계 tool 차단 |
| ③ | 검증·소유자 없는 agent가 막 붙는다 | 승인 게이트 (owner + Evaluation) |
| ④ | agent가 폭주해 비용이 터진다 | harness 하드캡 (maxIterations) |
| ⑤ | 사람이 agent로 권한을 우회한다 | 사용자 신원 Cedar 판정 (D3) |
| ⑥ | 무슨 일이 있었는지 추적 안 된다 | 네이티브 관측·감사 |

---

## 2. 해결 — AgentCore 3평면 거버넌스

```mermaid
graph TB
    User([User])
    subgraph CP["🔴 CONTROL — 오케스트레이션(권한 없음)"]
        PA["Platform Agent (Runtime)<br/>intent분석→경계선택→통합"]
    end
    subgraph EP["🟢 ENFORCEMENT — 권한경계 강제"]
        H["security/engineering/financial harness<br/>+ Gateway(AWS_IAM) + Cedar(ENFORCE) + 하드캡"]
    end
    subgraph GP["🟡 GOVERNANCE — 카탈로그·라이프사이클"]
        REG["Registry<br/>등록·승인·소유·Evaluation"]
    end
    OPS["⚙️ OPERATIONS — CloudWatch Allow/DenyDecisions · CloudTrail"]
    User --> PA -->|"InvokeHarness<br/>(consultation only)"| H
    H -->|"tool 인가"| Cedar2["Cedar: 경계 밖 tool DENY"]
    GP -. "등록≠연결: 승인=discovery, 차단=Cedar" .-> EP
    EP --> OPS
    GP --> OPS
    style CP fill:#ffebee
    style EP fill:#e8f5e9
    style GP fill:#fff8e1
    style OPS fill:#f3e5f5
```

> **한 문장**: Platform Agent는 오케스트레이션만, Registry는 카탈로그만,
> **Harness가 권한경계를 강제**하고, Agent 간 통신은 정보교환만, 실제 tool 실행은 각 경계 안에서만.

세 평면이 책임을 나눠 가진다:

| 평면 | 책임 | 핵심 리소스 |
|---|---|---|
| 🟢 **Enforcement** | 권한경계 격리·tool 인가·폭주 차단 | harness + IAM role · Gateway(AWS_IAM) · Cedar |
| 🟡 **Governance** | 등록·승인·소유·평가 | Registry |
| 🔴 **Control** | 오케스트레이션(권한 0)·A2A | Platform Agent |
| ⚙️ Operations | 관측·감사 (가로지름) | CloudWatch · CloudTrail |

**시간축 한 겹 더 (Evaluation)**: Cedar가 *공간적* 경계("이 호출 허용?")라면, Evaluation은
*시간적* 경계("여전히 믿을 만한가?"). "한 번 승인 = 영구 신뢰"의 함정을 입구 게이트 +
온라인 지속평가로 막는다.

---

## 3. 두 개의 기둥 — 왜 Registry이고, 왜 Harness를 나눴나

거버넌스 전체가 이 두 설계 결정 위에 선다.

### 기둥 ① Registry = Agent/Skill/MCP 중앙 집중화 (인벤토리의 단일 진실)

| 질문 | Registry 없이 | Registry로 |
|---|---|---|
| 우리 회사에 agent·tool이 **몇 개** 있나 | 아무도 모름 (Shadow AI) | 한 곳에 **전부 등록** (MCP/A2A Agent/Skill) |
| 이 agent **누가 만들었나** | 추적 불가 | owner 필수 — 없으면 등록 거부 |
| **검증된** agent인가 | 알 수 없음 | Evaluation 통과해야 승인 |
| 자연어로 **찾을** 수 있나 | 불가 | 시맨틱 검색 |

> **핵심**: Registry는 **카탈로그(인벤토리)이지 런타임 라우터가 아니다.** 단 — **등록 ≠ 연결.**
> 명부에 올랐다고 자동으로 호출 가능해지지 않는다. 그 간극을 동기화가 메운다 (Lab 5).

### 기둥 ② Harness 분리 = 권한경계 (부서가 아니라 "권한의 단위")

| 왜 | 설명 |
|---|---|
| **부서명이 아니라 권한경계** | "재무팀"이 아니라 "재무 데이터에 접근할 수 있는 권한 단위". 사람은 부서를 옮기지만 **권한경계는 안정적**. |
| **격리** | 각 harness = 전용 IAM 실행역할 = 독립 권한 영역. engineering이 뚫려도 financial 도구엔 못 닿음. |
| **Cedar 판정의 주어** | harness의 IAM 역할이 곧 Cedar 정책의 principal. "누가 이 도구를 쓰려 하나"를 **권한경계 단위로** 판정. |
| **사람 이동에 강함** | Alice가 재무→엔지니어링 이동 시 권한경계 자격만 재배정 — 정책은 불변. |

> **핵심**: harness를 나눈 건 조직도를 베낀 게 아니라 **권한의 경계선을 그은 것**.

---

## 4. 기업 문제 → 해소 → AgentCore가 푸는 방식

> "현장 언어로 겪는 문제 → 어떻게 풀리나 → AgentCore의 **어느 레벨에서 어떻게**".
> 각 항목은 Track 1·2 Lab에서 직접 실행해 확인한다.

| # | 기업이 겪는 문제 | 해소 | AgentCore — 어느 레벨에서 | Lab |
|---|---|---|---|---|
| 1 | "엔지니어링 AI가 시키지도 않은 **재무 데이터까지** 꺼내본다" | 도구 쓰려는 그 순간 정책이 검사, 경계 밖은 숨기고 거부 | **Gateway + Cedar** — principal=harness IAM역할(IamEntity), ENFORCE DENY | [Lab 2](../track1-handson/lab2-boundary-deny.md) |
| 2-A | "AI가 **자기 권한으로 남의 도구를 대신 실행**" | AI 신원(권한경계 소속)으로 호출 판정 | **Cedar — Agent 신원** | [Lab 2](../track1-handson/lab2-boundary-deny.md) |
| 2-B | "재무팀 사람이 **엔지니어링 AI를 시켜** 권한 우회" | 누가 시켰는지(사용자 자격)를 정책까지 전달해 거부 | **Identity + Cedar — 사용자 신원(OAuthUser)** | [Track 2](../track2-advanced/) |
| 3 | "누가 했는지 안 남고, 직원 **권한이 통째로** 흘러감" | 신원 분리 유지 + 최소 scope만 위임 | **Identity — OBO token-exchange** | [Track 2](../track2-advanced/) |
| 4 | "AI가 **무한 루프**·과호출로 비용 폭증" | 실행 단위에 하드 상한 → 자동 중단 | **Harness — 네이티브 하드캡** | (Lab 2 변형) |
| 5 | "**총괄 AI가 하위 권한을 다 빨아들이면** 분리 붕괴" | 총괄은 '물어보기'만, 실행·위임 차단 | **Control + IAM** — InvokeHarness만, 권한 0 | [Lab 6](../track1-handson/lab6-orchestration.md) |
| 6 | "**'승인'했는데 실제론 안 바뀐다**, 승인과 작동이 따로" | 승인→자동 연결, 폐기→즉시 차단(kill switch) | **Registry + 동기화 + Gateway/Cedar** | [Lab 5](../track1-handson/lab5-sync-killswitch.md) |
| 7 | "검증·소유자 없는 AI가 그냥 등록돼 쓰인다" | 승인엔 owner + 평가 통과 필수, 미달 거부 | **Registry — 승인 게이트 / Evaluation** | [Lab 3](../track1-handson/lab3-approval-gate.md) · [Lab 4](../track1-handson/lab4-observability-eval.md) |
| 8 | "**제대로 통제되는지 볼 화면이 없다**, 거부 급증해도 모름" | 모든 정책 결정 가시화 + 이상 자동 경보 | **Observability — 네이티브** | [Lab 4](../track1-handson/lab4-observability-eval.md) |

> **읽는 법**: 같은 "권한 우회"라도 **2-A(AI 신원)** 와 **2-B(사용자 신원)** 는 Cedar principal이
> 다르다 (IamEntity vs OAuthUser) → Gateway도 다르다 (AWS_IAM vs CUSTOM_JWT).

---

## 5. 핵심 시나리오 미리보기 — D2 권한경계 차단

가장 핵심적인 한 장면. engineering agent가 재무 비용 도구를 부르면 어떻게 되나:

```mermaid
sequenceDiagram
    actor C as engineering 호출자
    participant H as engineering harness
    participant Cedar as Gateway + Cedar(ENFORCE)
    C->>H: "비용 리포트 뽑아줘"
    H->>Cedar: cost_report 호출 (principal=engineering-role)
    Cedar->>Cedar: principal == financial-role? ✗
    Cedar-->>H: DENY (tools/list에서 미노출 → 우회 실패)
    Note over Cedar: financial harness만 ALLOW
```

> agent가 아무리 똑똑하게 우회를 시도해도, **도구에 손대는 순간 Cedar가 권한경계로 막는다.**
> 이것을 [Lab 2](../track1-handson/lab2-boundary-deny.md)에서 직접 실행해 확인한다.

---

## 6. "왜 AgentCore 거버넌스가 따로 필요한가" — 한 장 요약

```mermaid
graph TB
    Q["기존 RBAC로 충분하지 않나?"]
    Q --> A1["경계 격리·tool 통제만이면<br/>RBAC 연장으로 일부 가능"]
    Q --> A2["⭐ 폭주·tool조합·권한누출<br/>= agent라서 새로 생긴 위험"]
    A2 --> Native["AgentCore 네이티브로 해소:<br/>하드캡 · OBO attenuation ·<br/>Cedar 결정론적 게이팅 · 지속 Evaluation"]
    Native --> Diff["= 별도 솔루션 구축 없이<br/>AgentCore가 이미 가진 거버넌스 레이어로 푼다"]
    style A2 fill:#fff3e0
    style Diff fill:#c8e6c9
```

> **결론**: agent가 만들어낸 새로운 위험(폭주·tool 조합·권한 누출)은 사람 중심 RBAC로 못 막는다.
> AgentCore는 이것을 **이미 가진 네이티브 기능**으로 해소한다 — 우리가 만드는 건 "거버넌스 엔진"이
> 아니라 그 레이어를 **설정·연결**하는 것뿐이다.

---

## 다음 단계

- **개발자·운영자** → [Track 1 실습](../track1-handson/lab0-setup.md): 자기 계정에 배포하고 위 시나리오를 직접 실행
- **신원 심화** → [Track 2 고급](../track2-advanced/): 사용자 신원 기반 통제 (D3/OBO)
- **개념 더 보기** → [아키텍처](../../docs/architecture.md) · [핵심 개념](../../docs/concepts.md)
