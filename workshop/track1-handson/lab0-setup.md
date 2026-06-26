# Lab 0 — 환경 준비

> 소요 ~5분 · 예상 비용 $0 · 선행 없음

## 이 Lab에서 하는 것
워크샵 실행 환경(AWS 자격 + Node + Python)을 준비한다.

## 권장 환경: AWS CloudShell
브라우저에서 AWS 콘솔 → 우상단 CloudShell 아이콘. Node·Python·git·aws CLI가 이미 설치돼 있다.
(로컬 Linux/Mac도 가능. Windows는 인코딩·런처 함정이 있어 CloudShell 권장.)

## 1. 자격 확인
```bash
aws sts get-caller-identity
```
기대: 본인 계정 ID(`<YOUR_ACCOUNT_ID>`)와 ARN 출력.

## 2. 리포 클론 + 의존성
```bash
git clone <THIS_REPO_URL>
cd agentcore-governance-workshop/infra
npm install
```

## 3. 리전 설정 (기본 us-east-1)
```bash
export CDK_DEFAULT_REGION=us-east-1
```

## 4. (Track1 Lab 6용) uv 설치 — 선택
Lab 6 의 Platform Agent Runtime 배포에 uv 가 필요하다. CloudShell 엔 기본 설치돼 있지 않으니 미리 설치해 두면 편하다 (Lab 6 에서 설치해도 됨).
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

## 다음
[Lab 1 — 배포](lab1-deploy.md)
