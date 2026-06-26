import * as path from 'path';
import { CfnOutput, Duration, Stack, StackProps } from 'aws-cdk-lib';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import { Construct } from 'constructs';

/**
 * GovToolsStack -- gov MCP tool 백엔드 Lambda.
 *
 * Phase 1은 **mock** 두 개:
 *   org_search   (permit-all)   -- 전 권한경계 허용
 *   cost_report  (financial-only) -- Cedar가 financial 경계만 permit
 *
 * 둘 다 외부 의존성 0(AOSS/DDB 없음, canned JSON). GovGatewayStack이 이
 * 함수 ARN을 props로 받아 MCP target으로 연결한다. Phase 5에서 각 Lambda
 * 내부만 실 AWS read-only(Cost Explorer 등)로 교체 -- target 이름·Cedar
 * 정책은 불변이라 Enforcement 메커니즘 재검증이 불필요하다.
 */
export class GovToolsStack extends Stack {
  readonly orgSearchFn: lambda.IFunction;
  readonly costReportFn: lambda.IFunction;
  // ★ Phase 8 동기화 데모용. CDK는 Gateway에 연결하지 않는다(등록≠연결).
  //   registry 승인 후 gov_sync가 target+Cedar permit을 만들어야 호출 가능.
  readonly auditReportFn: lambda.IFunction;
  // ★ D3(user-level Confused Deputy)용 engineering 경계 mock tool.
  //   CDK는 Lambda만 만든다 -- gov-user-gateway(CUSTOM_JWT) target+OAuthUser Cedar
  //   정책은 deploy_user_gateway_d3.py 스크립트가 붙인다(JWT Gateway가 스크립트
  //   관리라 코어 CDK와 분리). gov-shared-gateway-role이 gov-* invoke를 이미 커버.
  readonly eksRestartFn: lambda.IFunction;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    const lambdasRoot = path.join(__dirname, '..', '..', 'lambdas');

    // 순수 Python(canned JSON), 의존성 0 -> 번들링 없이 fromAsset.
    this.orgSearchFn = new lambda.Function(this, 'GovOrgSearchFn', {
      functionName: 'gov-org-search',
      description: 'gov org_search tool (permit-all). Mock canned search; Phase 5 -> real backend.',
      runtime: lambda.Runtime.PYTHON_3_13,
      handler: 'index.handler',
      code: lambda.Code.fromAsset(path.join(lambdasRoot, 'org-search')),
      timeout: Duration.seconds(15),
      memorySize: 128,
      logRetention: logs.RetentionDays.ONE_WEEK,
      environment: { LOG_LEVEL: 'INFO' },
    });

    this.costReportFn = new lambda.Function(this, 'GovCostReportFn', {
      functionName: 'gov-cost-report',
      description: 'gov cost_report tool (financial-only). Mock canned report; Phase 5 -> Cost Explorer.',
      runtime: lambda.Runtime.PYTHON_3_13,
      handler: 'index.handler',
      code: lambda.Code.fromAsset(path.join(lambdasRoot, 'cost-report')),
      timeout: Duration.seconds(15),
      memorySize: 128,
      logRetention: logs.RetentionDays.ONE_WEEK,
      environment: { LOG_LEVEL: 'INFO' },
    });

    // audit_report -- Phase 8 동기화 데모 전용. CDK는 target/Cedar를 만들지 않음.
    this.auditReportFn = new lambda.Function(this, 'GovAuditReportFn', {
      functionName: 'gov-audit-report',
      description: 'gov audit_report tool (financial-only). Phase 8 동기화 데모: 등록≠연결, 승인 후 gov_sync가 연결.',
      runtime: lambda.Runtime.PYTHON_3_13,
      handler: 'index.handler',
      code: lambda.Code.fromAsset(path.join(lambdasRoot, 'audit-report')),
      timeout: Duration.seconds(15),
      memorySize: 128,
      logRetention: logs.RetentionDays.ONE_WEEK,
      environment: { LOG_LEVEL: 'INFO' },
    });

    // eks_restart -- D3 engineering 경계 mock tool. 실제 EKS 미접촉(canned JSON).
    //   gov-user-gateway target/Cedar는 deploy_user_gateway_d3.py가 연결.
    this.eksRestartFn = new lambda.Function(this, 'GovEksRestartFn', {
      functionName: 'gov-eks-restart',
      description: 'gov eks_restart tool (engineering-only). Mock canned restart; D3 user-level Confused Deputy.',
      runtime: lambda.Runtime.PYTHON_3_13,
      handler: 'index.handler',
      code: lambda.Code.fromAsset(path.join(lambdasRoot, 'eks-restart')),
      timeout: Duration.seconds(15),
      memorySize: 128,
      logRetention: logs.RetentionDays.ONE_WEEK,
      environment: { LOG_LEVEL: 'INFO' },
    });

    new CfnOutput(this, 'GovOrgSearchFnArn', {
      value: this.orgSearchFn.functionArn,
      description: 'gov org_search tool Lambda ARN (permit-all)',
      exportName: 'GovOrgSearchFnArn',
    });
    new CfnOutput(this, 'GovCostReportFnArn', {
      value: this.costReportFn.functionArn,
      description: 'gov cost_report tool Lambda ARN (financial-only)',
      exportName: 'GovCostReportFnArn',
    });
    new CfnOutput(this, 'GovAuditReportFnArn', {
      value: this.auditReportFn.functionArn,
      description: 'gov audit_report tool Lambda ARN (Phase 8 동기화 데모, 미연결)',
      exportName: 'GovAuditReportFnArn',
    });
    new CfnOutput(this, 'GovEksRestartFnArn', {
      value: this.eksRestartFn.functionArn,
      description: 'gov eks_restart tool Lambda ARN (D3 engineering-only, gov-user-gateway)',
      exportName: 'GovEksRestartFnArn',
    });
  }
}
