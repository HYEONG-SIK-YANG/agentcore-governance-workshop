import { CfnOutput, Fn, Stack, StackProps } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import * as logs from "aws-cdk-lib/aws-logs";
import {
  AwsCustomResource,
  AwsCustomResourcePolicy,
  PhysicalResourceId,
  PhysicalResourceIdReference,
} from "aws-cdk-lib/custom-resources";
import { Construct } from "constructs";

const AGENTCORE_SERVICE = "bedrock-agentcore-control";

/**
 * GovRegistryStack -- Governance Plane 카탈로그(gov-registry)의 **본체만** 생성.
 *
 * 왜 record는 여기서 안 만드나: CreateRegistryRecord는 CREATING→DRAFT로 가는
 * 비동기 lifecycle이라 CFN custom resource로 terminal status를 폴링하지 않으면
 * silent CREATE_FAILED 위험이 있다(plan 기술부채). 또 G1의 핵심 메시지인
 * **"등록≠연결"**(승인이 런타임을 자동강제하지 않음)은 정적 인프라가 아니라
 * 런타임 시연이 본질 -> record 등록·승인(DRAFT→PENDING→APPROVED) + "승인해도
 * Cedar가 막는다/안 막아도 Cedar permit이면 호출된다"는 데모 스크립트(Task 1.5)
 * 에서 boto3로 라이브 수행한다.
 *
 * authorizerType=AWS_IAM: 코어 노선(agent 신원, SigV4)과 정합.
 * approvalConfiguration.autoApproval=false: 명시적 curator 승인 워크플로 시연.
 */
export class GovRegistryStack extends Stack {
  readonly registryId: string;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    const crRole = new iam.Role(this, "GovRegistryCrRole", {
      assumedBy: new iam.ServicePrincipal("lambda.amazonaws.com"),
      description: "gov RegistryStack -- CR role for CreateRegistry.",
      managedPolicies: [
        iam.ManagedPolicy.fromAwsManagedPolicyName("service-role/AWSLambdaBasicExecutionRole"),
      ],
    });
    crRole.addToPolicy(
      new iam.PolicyStatement({
        actions: [
          "bedrock-agentcore:CreateRegistry",
          "bedrock-agentcore:UpdateRegistry",
          "bedrock-agentcore:DeleteRegistry",
          "bedrock-agentcore:GetRegistry",
          "bedrock-agentcore:ListRegistries",
          // CreateRegistry는 내부적으로 workload identity를 만든다(라이브 검증:
          // "Unable to create workload identity because access was denied" →
          // CREATE_FAILED). CR role에 workload-identity 권한 필수.
          "bedrock-agentcore:CreateWorkloadIdentity",
          "bedrock-agentcore:DeleteWorkloadIdentity",
          "bedrock-agentcore:GetWorkloadIdentity",
          "bedrock-agentcore:ListWorkloadIdentities",
        ],
        resources: ["*"],
      }),
    );

    // CreateRegistry 응답은 registryArn만 반환(registryId 없음 -- 라이브 introspect로
    // 확인). physicalResourceId를 registryArn으로 잡는다. delete/get은 registryId를
    // 요구하지만 **registryId 자리에 전체 ARN을 그대로 넣어도 API가 수용**함을 라이브로
    // 검증했다(get_registry(registryId=<full arn>) -> READY). 따라서 onDelete에서는
    // PhysicalResourceIdReference(=registryArn)를 registryId로 그대로 넘긴다.
    //
    // ★ 과거 버그: registryId에 Fn.select(1, Fn.split("registry/", <PhysicalResourceId
    //   Reference>))를 썼는데, CFN 내장함수(Fn.split/select)를 AwsCustomResource onDelete
    //   파라미터에서 PhysicalResourceIdReference 토큰과 조합하면 SDK 호출 시점에 빈 값으로
    //   깨져 "No value provided for input HTTP label: registryId"로 DELETE_FAILED가 났다
    //   (cdk destroy 재현). ARN 전체를 그대로 넘기는 지금 방식이 단순하고 견고하다.
    const registryCr = new AwsCustomResource(this, "GovRegistry", {
      onCreate: {
        service: AGENTCORE_SERVICE,
        action: "createRegistry",
        parameters: {
          name: "gov-registry",
          description: "gov catalog -- Agent/MCP/Skill records (등록≠연결: 런타임 차단은 Cedar).",
          authorizerType: "AWS_IAM",
          approvalConfiguration: { autoApproval: false },
        },
        physicalResourceId: PhysicalResourceId.fromResponse("registryArn"),
      },
      onDelete: {
        service: AGENTCORE_SERVICE,
        action: "deleteRegistry",
        parameters: {
          registryId: new PhysicalResourceIdReference(),
        },
        ignoreErrorCodesMatching: "ValidationException|ResourceNotFoundException",
      },
      role: crRole,
      installLatestAwsSdk: true,
      logRetention: logs.RetentionDays.ONE_WEEK,
    });
    registryCr.node.addDependency(crRole);

    // registryArn = physicalId. id는 ARN에서 파생.
    this.registryId = Fn.select(1, Fn.split("registry/", registryCr.getResponseField("registryArn")));

    new CfnOutput(this, "GovRegistryId", {
      value: this.registryId,
      description: "gov-registry id (Governance Plane catalog)",
      exportName: "GovRegistryId",
    });
  }
}
