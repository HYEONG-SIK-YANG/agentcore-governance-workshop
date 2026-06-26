import { CfnOutput, RemovalPolicy, Stack, StackProps } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import * as s3 from "aws-cdk-lib/aws-s3";
import { Construct } from "constructs";

interface GovControlStackProps extends StackProps {
  readonly bedrockModelId?: string;
}

/**
 * GovControlStack -- Control Plane의 gov_platform_agent (AgentCore Runtime).
 *
 * gov.md §5·§6: Platform Agent는 오케스트레이터다. tool 직접 실행 없음·권한 없음.
 * intent 분석 → 권한경계(security/engineering/financial) 선택 → consult_boundary
 * (InvokeHarness)로 경계 harness에 정보 요청 → 결과 통합.
 *
 * 구현 방식 (Phase 3 검증 게이트):
 *   - harness는 다른 harness를 호출 못함(tools에 agent 타입 없음) → Platform은
 *     **AgentCore Runtime**(Strands 코드, Direct code deployment ZIP, Docker 불필요).
 *   - A2A consultation-only는 네이티브 강제가 없으므로 **IAM scope로 통제**:
 *     이 스택은 Platform 실행역할에 InvokeHarness만 부여하고 tool/Gateway/CallTool
 *     권한은 일절 주지 않는다 = Platform은 경계 agent에 "물어볼" 수만 있고, tool을
 *     직접 실행하거나 경계 agent에 권한을 행사시킬 수 없다.
 *
 * 이 스택이 만드는 것 = Platform 실행역할 + ZIP 배포용 S3 버킷.
 * Runtime 자체(CreateAgentRuntime)는 ZIP을 S3에 올린 뒤 만들어야 하므로
 * scripts/deploy_platform_runtime.py(boto3)가 담당한다(CDK는 코드-S3 의존성을
 * 자연스럽게 못 다룸 + Runtime이 비동기 lifecycle).
 */
export class GovControlStack extends Stack {
  readonly platformRoleArn: string;
  readonly deployBucketName: string;

  constructor(scope: Construct, id: string, _props?: GovControlStackProps) {
    super(scope, id, _props);

    // ZIP 배포 패키지 업로드용 버킷 (deploy_platform_runtime.py가 사용).
    const deployBucket = new s3.Bucket(this, "GovPlatformDeployBucket", {
      bucketName: `gov-platform-code-${this.account}-${this.region}`,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      encryption: s3.BucketEncryption.S3_MANAGED,
      removalPolicy: RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
    });
    this.deployBucketName = deployBucket.bucketName;

    // Platform Agent 실행역할 -- AgentCore Runtime이 assume.
    const role = new iam.Role(this, "GovPlatformRole", {
      roleName: "gov-platform-role",
      description:
        "gov_platform_agent Runtime execution role -- InvokeHarness(consultation) + Bedrock model only. NO tool/Gateway/CallTool perms (consultation-only).",
      assumedBy: new iam.ServicePrincipal("bedrock-agentcore.amazonaws.com", {
        conditions: {
          ArnLike: {
            "aws:SourceArn": `arn:aws:bedrock-agentcore:${this.region}:${this.account}:*`,
          },
          StringEquals: { "aws:SourceAccount": this.account },
        },
      }),
    });

    new iam.Policy(this, "GovPlatformPolicy", {
      policyName: "gov-platform-policy",
      roles: [role],
      statements: [
        // ★ A2A consultation-only의 핵심: 경계 harness에 "물어볼"(invoke) 권한만.
        //   InvokeHarness는 내부적으로 InvokeAgentRuntime을 harness 리소스에 대해
        //   수행하므로 둘 다 필요(라이브 검증: InvokeHarness만 주면 AccessDenied
        //   "not authorized to perform InvokeAgentRuntime on harness/..."). 단 둘 다
        //   resource를 harness/*로 한정하고 CallTool/InvokeGateway는 주지 않는다
        //   -> Platform은 경계 agent에 "물어볼" 수만 있고, tool을 직접 실행하거나
        //   경계 agent에 권한을 행사시킬 수 없다 (권한 위임 차단).
        new iam.PolicyStatement({
          sid: "ConsultBoundaryHarnessesOnly",
          actions: [
            "bedrock-agentcore:InvokeHarness",
            "bedrock-agentcore:InvokeAgentRuntime",
          ],
          resources: [`arn:aws:bedrock-agentcore:${this.region}:${this.account}:harness/*`],
        }),
        // Platform agent 자신의 LLM 추론용 (intent 분석·결과 통합).
        new iam.PolicyStatement({
          actions: ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
          resources: [
            `arn:aws:bedrock:${this.region}:${this.account}:inference-profile/*`,
            "arn:aws:bedrock:us-east-1::foundation-model/*",
            "arn:aws:bedrock:us-east-2::foundation-model/*",
            "arn:aws:bedrock:us-west-2::foundation-model/*",
          ],
        }),
        new iam.PolicyStatement({
          actions: [
            "logs:CreateLogGroup",
            "logs:CreateLogStream",
            "logs:PutLogEvents",
            "logs:DescribeLogStreams",
          ],
          resources: [
            `arn:aws:logs:${this.region}:${this.account}:log-group:/aws/bedrock-agentcore/*`,
          ],
        }),
      ],
    });
    this.platformRoleArn = role.roleArn;

    new CfnOutput(this, "GovPlatformRoleArn", {
      value: this.platformRoleArn,
      description: "gov_platform_agent Runtime execution role (InvokeHarness only = consultation-only)",
      exportName: "GovPlatformRoleArn",
    });
    new CfnOutput(this, "GovPlatformDeployBucketName", {
      value: this.deployBucketName,
      description: "S3 bucket for gov_platform_agent ZIP deployment package",
      exportName: "GovPlatformDeployBucket",
    });
  }
}
