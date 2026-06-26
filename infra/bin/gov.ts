#!/usr/bin/env node
import 'source-map-support/register';
import * as cdk from 'aws-cdk-lib';
import { GovToolsStack } from '../lib/gov-tools-stack';
import { GovGatewayStack } from '../lib/gov-gateway-stack';
import { GovPolicyEngineStack, GovPolicyStack } from '../lib/gov-policy-stack';
import { GovRegistryStack } from '../lib/gov-registry-stack';
import { GovControlStack } from '../lib/gov-control-stack';
import { GovOpsStack } from '../lib/gov-ops-stack';

// gov 전용 엔트리 (acharness import 없음). 권한경계 3평면 거버넌스, prefix gov.
//
// 스택 의존성 (순환참조 회피 -- gov-policy-stack.ts 헤더 주석 참조):
//   GovToolsStack         : mock tool Lambda (deps 0)
//   GovPolicyEngineStack  : Cedar PolicyEngine (deps 0)
//   GovGatewayStack       : Gateway(+engine attach) + 경계 harness  (→ tools, engine)
//   GovPolicyStack        : Cedar IamEntity 정책 3개                 (→ engine, gateway ARN)
//   GovRegistryStack      : gov-registry 카탈로그 (deps 0, Governance)
//   GovControlStack       : gov_platform_agent role(InvokeHarness only)+배포버킷 (deps 0, Control)
//
// 평면 매핑: Enforcement = Tools+PolicyEngine+Gateway+Policy / Governance = Registry
//           / Control = Control(platform shell). Operations = 배포 후 관측(데모).

const app = new cdk.App();
const account = process.env.CDK_DEFAULT_ACCOUNT;
if (!account) {
  throw new Error(
    'CDK_DEFAULT_ACCOUNT 가 설정되지 않았습니다. ' +
    'aws configure 후 `npx cdk deploy` 를 실행하면 자동 주입됩니다.'
  );
}
const env = { account, region: process.env.CDK_DEFAULT_REGION ?? 'us-east-1' };

// --- Enforcement Plane ---
const tools = new GovToolsStack(app, 'GovToolsStack', { env });

const policyEngine = new GovPolicyEngineStack(app, 'GovPolicyEngineStack', { env });

const gateway = new GovGatewayStack(app, 'GovGatewayStack', {
  env,
  orgSearchFn: tools.orgSearchFn,
  costReportFn: tools.costReportFn,
  auditReportFn: tools.auditReportFn,  // Phase 8: invoke 권한만, target은 동기화가 연결
  policyEngineArn: policyEngine.policyEngineArn,
});
gateway.addDependency(tools);
gateway.addDependency(policyEngine);

const policy = new GovPolicyStack(app, 'GovPolicyStack', {
  env,
  policyEngineId: policyEngine.policyEngineId,
  govGatewayArn: gateway.govGatewayArn,
});
policy.addDependency(policyEngine);
policy.addDependency(gateway);

// --- Governance Plane ---
new GovRegistryStack(app, 'GovRegistryStack', { env });

// --- Control Plane (shell) ---
new GovControlStack(app, 'GovControlStack', { env });

// --- Operations Plane (Phase 8 통지 + Phase 9 이상 감지) ---
const ops = new GovOpsStack(app, 'GovOpsStack', {
  env,
  govGatewayId: gateway.govGatewayId,
});
ops.addDependency(gateway);

app.synth();
