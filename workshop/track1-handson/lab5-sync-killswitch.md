# Lab 5 — 등록 ≠ 연결: 동기화 + kill switch ★클라이맥스

> 소요 ~10분 · 예상 비용 $0 · 선행 Lab 3

## 이 Lab에서 배우는 것
Registry 승인은 "검색 가능"일 뿐, 실제 호출엔 Gateway target + Cedar permit 이 필요하다.
승인 이벤트가 그것을 자동 생성(동기화)하고, 폐기는 즉시 차단(kill switch)한다.

## 1. 실행
```bash
python scripts/gov_sync.py --demo
```

## 2. 기대 출력 (6단계 라이프사이클)
```
① 등록        → registry 에 DRAFT
② 미연결 호출  → ❌ 호출 불가 (target/permit 없음)
③ 승인+동기화  → Gateway target + Cedar permit 생성
④ 호출        → ✅ 호출 가능
⑤ 폐기(DEPRECATED) → kill switch
⑥ 차단        → ❌ target 삭제 + permit 제거 → 즉시 호출 불가
```

## 3. 콘솔에서 증거 확인
Bedrock AgentCore → Gateway → Targets 에서 동기화 단계에 target 이 생성·삭제되는 것을 실시간 관찰.

## 4. 왜 이렇게 되는가 (개념)
"등록 ≠ 연결" — 승인은 카탈로그 상태 변경일 뿐. 런타임 호출 가능성은 Gateway+Cedar 가 결정.
동기화 Lambda 가 그 간극을 메우고, kill switch 로 폐기를 즉시 강제한다.

## 다음
[Lab 6 — 오케스트레이션](lab6-orchestration.md)
