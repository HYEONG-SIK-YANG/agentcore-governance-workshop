import * as path from 'path';
import { CfnOutput, Duration, Stack, StackProps } from 'aws-cdk-lib';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as events from 'aws-cdk-lib/aws-events';
import * as targets from 'aws-cdk-lib/aws-events-targets';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as cloudwatch from 'aws-cdk-lib/aws-cloudwatch';
import * as cwActions from 'aws-cdk-lib/aws-cloudwatch-actions';
import { Construct } from 'constructs';

interface GovOpsStackProps extends StackProps {
  /** gov Gateway id (메트릭 TargetResource dimension). GatewayStack에서 주입. */
  readonly govGatewayId: string;
}

/**
 * GovOpsStack -- Operations 평면: 거버넌스 통지(Phase 8) + 이상 감지(Phase 9).
 *
 * Phase 8 (C0 보조): Registry "Pending Approval" 이벤트 → sync-notify Lambda.
 *   검증 게이트(8.0) 결과 Registry는 APPROVED를 EventBridge로 발행하지 않고
 *   "Pending Approval"만 발행한다(source=aws.bedrock-agentcore). 따라서 자동 동기화는
 *   승인 워크플로(gov_governance.approve_gate → gov_sync)가 직접 하고, EventBridge는
 *   "누가 승인을 기다리는가" 통지(거버넌스 가시성)에 쓴다.
 *
 * Phase 9 (F1 확장 — 이상 감지): DenyDecisions(경계 위반 차단) 메트릭에 CloudWatch
 *   Alarm. 현재까지의 관측은 "현황 집계(수동 조회)"뿐 — 자동 감지/경보가 거버넌스를
 *   완성한다. "DenyDecisions 급증 = 경계 위반 반복 시도 = 이상"을 알람으로 탐지.
 *
 * 알람·이벤트 통지처 = SNS topic (구독은 운영자가 추가; 데모는 topic·alarm 존재로 증명).
 */
export class GovOpsStack extends Stack {
  constructor(scope: Construct, id: string, props: GovOpsStackProps) {
    super(scope, id, props);

    const lambdasRoot = path.join(__dirname, '..', '..', 'lambdas');

    // --- 거버넌스 통지 SNS topic (승인 대기 + 이상 알람 공용) ---
    const topic = new sns.Topic(this, 'GovGovernanceTopic', {
      topicName: 'gov-governance-notifications',
      displayName: 'gov 거버넌스 통지 (승인 대기·이상 감지)',
    });

    // --- Phase 8: Pending Approval 통지 Lambda ---
    const notifyFn = new lambda.Function(this, 'GovSyncNotifyFn', {
      functionName: 'gov-sync-notify',
      description: 'gov 승인 대기 통지 (Registry Pending Approval EventBridge 핸들러).',
      runtime: lambda.Runtime.PYTHON_3_13,
      handler: 'index.handler',
      code: lambda.Code.fromAsset(path.join(lambdasRoot, 'sync-notify')),
      timeout: Duration.seconds(30),
      memorySize: 128,
      logRetention: logs.RetentionDays.ONE_WEEK,
      environment: { LOG_LEVEL: 'INFO', SNS_TOPIC_ARN: topic.topicArn },
    });
    notifyFn.addToRolePolicy(new iam.PolicyStatement({
      actions: ['bedrock-agentcore:GetRegistryRecord'],
      resources: ['*'],
    }));
    topic.grantPublish(notifyFn);

    // --- Phase 8: EventBridge rule (Registry Pending Approval → notify) ---
    const pendingRule = new events.Rule(this, 'GovPendingApprovalRule', {
      ruleName: 'gov-registry-pending-approval',
      description: 'gov Registry record가 승인 대기로 전이되면 통지 Lambda 트리거.',
      eventPattern: {
        source: ['aws.bedrock-agentcore'],
        detailType: ['Registry Record State changed to Pending Approval'],
      },
    });
    pendingRule.addTarget(new targets.LambdaFunction(notifyFn));

    // --- Phase 9: 거버넌스 이상 감지 알람 (DenyDecisions 급증) ---
    // dimension은 라이브 검증값(gov_observability.py / 메트릭 조회):
    //   TargetResource=<gatewayId>, OperationName=PartiallyAuthorizeActions, Mode=ENFORCE
    // ToolName/Policy를 안 박으면 그 게이트의 모든 tool DENY를 합산 = "경계 위반 총량" 감시.
    const denyMetric = new cloudwatch.Metric({
      namespace: 'AWS/Bedrock-AgentCore',
      metricName: 'DenyDecisions',
      dimensionsMap: {
        TargetResource: props.govGatewayId,
        OperationName: 'PartiallyAuthorizeActions',
        Mode: 'ENFORCE',
      },
      statistic: 'Sum',
      period: Duration.minutes(5),
    });
    const denyAlarm = new cloudwatch.Alarm(this, 'GovDenySurgeAlarm', {
      alarmName: 'gov-deny-decisions-surge',
      alarmDescription: '경계 위반(DENY) 급증 — agent가 권한경계 밖 tool을 반복 시도. 거버넌스 이상.',
      metric: denyMetric,
      threshold: 5,                // 5분간 DENY 5건 초과 = 반복 위반 시도
      evaluationPeriods: 1,
      comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
      treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
    });
    denyAlarm.addAlarmAction(new cwActions.SnsAction(topic));

    new CfnOutput(this, 'GovGovernanceTopicArn', {
      value: topic.topicArn,
      description: 'gov 거버넌스 통지 SNS topic (승인대기·이상감지)',
      exportName: 'GovGovernanceTopicArn',
    });
    new CfnOutput(this, 'GovDenyAlarmName', {
      value: denyAlarm.alarmName,
      description: 'gov DenyDecisions 급증 알람 (Phase 9 이상 감지)',
      exportName: 'GovDenyAlarmName',
    });
  }
}
