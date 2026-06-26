import { CfnOutput, Stack, StackProps } from 'aws-cdk-lib';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as logs from 'aws-cdk-lib/aws-logs';
import {
  AwsCustomResource,
  AwsCustomResourcePolicy,
  PhysicalResourceId,
  PhysicalResourceIdReference,
} from 'aws-cdk-lib/custom-resources';
import { Construct } from 'constructs';

// 분류 기준 = 부서명(sales/hr)이 아니라 권한경계(permission boundary).
// 각 경계는 전용 harness + 전용 IAM role(= Cedar IamEntity principal)을 갖는다.
const GOV_BOUNDARIES = ['security', 'engineering', 'financial'] as const;
type GovBoundary = (typeof GOV_BOUNDARIES)[number];

const AGENTCORE_SERVICE = 'bedrock-agentcore-control';

interface GovGatewayStackProps extends StackProps {
  /** org_search tool 백엔드 (permit-all). GovToolsStack에서 주입. */
  readonly orgSearchFn: lambda.IFunction;
  /** cost_report tool 백엔드 (financial-only). GovToolsStack에서 주입. */
  readonly costReportFn: lambda.IFunction;
  /** audit_report tool 백엔드 (Phase 8 동기화 데모). CDK는 Gateway target을 만들지 않고
   *  Lambda invoke permission만 부여 — target/Cedar 연결은 gov_sync(승인 동기화)가 한다. */
  readonly auditReportFn: lambda.IFunction;
  readonly bedrockModelId?: string;
  /**
   * Optional Cedar policy-engine ARN. When set, the gov Gateway is created AND
   * updated with policyEngineConfiguration={arn, mode:'ENFORCE'} on BOTH
   * onCreate and onUpdate, so the gov stack is the single source of truth for
   * the Gateway. Task 1.2 fills this prop instead of issuing a separate
   * UpdateGateway -- otherwise a gov-stack redeploy would PUT a payload without
   * the policy engine and silently detach Cedar (UpdateGateway is a full
   * replacement). Omitted (Task 1.1 standalone synth) -> field is left out.
   */
  readonly policyEngineArn?: string;
}

export class GovGatewayStack extends Stack {
  readonly govGatewayArn: string;
  readonly govGatewayUrl: string;
  readonly govGatewayId: string;
  readonly govGatewayRoleArn: string;
  readonly govOrgSearchTargetId: string;
  readonly govCostReportTargetId: string;
  readonly govBoundaryRoleArns: Record<GovBoundary, string>;

  constructor(scope: Construct, id: string, props: GovGatewayStackProps) {
    super(scope, id, props);

    const modelId = props.bedrockModelId ?? 'us.anthropic.claude-haiku-4-5-20251001-v1:0';  // inference profile (cross-region). The bare id 'claude-haiku-4-5-20251001'
    // is accepted by CreateHarness but ConverseStream rejects it at runtime
    // (on-demand FM not supported for this model -> needs the us. profile).

    // 1. gov Gateway execution role -- invokes the existing tool Lambdas.
    const gatewayRole = new iam.Role(this, 'GovGatewayExecutionRole', {
      roleName: 'gov-shared-gateway-role',
      description: 'gov shared Gateway execution role -- invokes MCP tool Lambdas (AWS_IAM inbound).',
      assumedBy: new iam.ServicePrincipal('bedrock-agentcore.amazonaws.com', {
        conditions: {
          StringEquals: { 'aws:SourceAccount': this.account },
        },
      }),
    });
    // Gateway가 mock tool Lambda를 호출. cost-report/org-search는 물론,
    // ★ Phase 8 동기화가 동적으로 붙이는 gov-* tool(예: gov-audit-report)도 커버하도록
    //   gov-* 함수 전체로 스코핑. (동기화 모듈은 IAM 비조작 — 권한은 인프라가 선언적 보장.)
    gatewayRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ['lambda:InvokeFunction'],
        resources: [`arn:aws:lambda:${this.region}:${this.account}:function:gov-*`],
      }),
    );
    gatewayRole.addToPolicy(
      new iam.PolicyStatement({
        actions: ['logs:CreateLogStream', 'logs:PutLogEvents', 'logs:CreateLogGroup'],
        resources: [`arn:aws:logs:${this.region}:${this.account}:log-group:/aws/bedrock-agentcore/*`],
      }),
    );
    gatewayRole.addToPolicy(
      new iam.PolicyStatement({
        actions: [
          'bedrock-agentcore:AuthorizeAction',
          'bedrock-agentcore:PartiallyAuthorizeActions',
          'bedrock-agentcore:GetPolicyEngine',
        ],
        resources: ['*'],
      }),
    );

    // 2. CreateGateway -- AWS_IAM authorizer (SigV4 inbound).
    //    authorizerConfiguration OMITTED (union carries only customJWTAuthorizer).
    //    policyEngineConfiguration is included on BOTH onCreate and onUpdate when
    //    props.policyEngineArn is set, so the gov stack is the single Gateway
    //    manager. Task 1.2 fills the prop instead of a separate UpdateGateway;
    //    that prevents a gov redeploy from PUT-ing a payload that drops Cedar
    //    (UpdateGateway is a full-replacement). When the prop is absent (Task 1.1
    //    standalone synth) the field is left out entirely.
    const policyEngineConfig = props.policyEngineArn
      ? { policyEngineConfiguration: { arn: props.policyEngineArn, mode: 'ENFORCE' } }
      : {};
    const gatewayCr = new AwsCustomResource(this, 'GovGatewayResource', {
      onCreate: {
        service: AGENTCORE_SERVICE,
        action: 'createGateway',
        parameters: {
          name: 'gov-shared-gateway',
          description: 'gov shared MCP Gateway (AWS_IAM SigV4 inbound; agent-identity ABAC).',
          roleArn: gatewayRole.roleArn,
          protocolType: 'MCP',
          authorizerType: 'AWS_IAM',
          ...policyEngineConfig,
        },
        physicalResourceId: PhysicalResourceId.fromResponse('gatewayId'),
      },
      onUpdate: {
        service: AGENTCORE_SERVICE,
        action: 'updateGateway',
        parameters: {
          gatewayIdentifier: new PhysicalResourceIdReference(),
          name: 'gov-shared-gateway',
          description: 'gov shared MCP Gateway (AWS_IAM SigV4 inbound; agent-identity ABAC).',
          roleArn: gatewayRole.roleArn,
          authorizerType: 'AWS_IAM',
          ...policyEngineConfig,
        },
        physicalResourceId: PhysicalResourceId.fromResponse('gatewayId'),
      },
      onDelete: {
        service: AGENTCORE_SERVICE,
        action: 'deleteGateway',
        parameters: { gatewayIdentifier: new PhysicalResourceIdReference() },
        // Lab 99는 cleanup_all.py(잔여 정리)를 cdk destroy보다 먼저 돌린다 → 그 시점에
        // gateway가 이미 삭제돼 있을 수 있다. "doesn't exist"를 무시해야 destroy가
        // DELETE_FAILED 없이 통과한다(ResourceNotFound/Validation 둘 다 대비).
        ignoreErrorCodesMatching: 'ResourceNotFoundException|ValidationException',
      },
      policy: AwsCustomResourcePolicy.fromStatements([
        new iam.PolicyStatement({
          actions: [
            'bedrock-agentcore:CreateGateway',
            'bedrock-agentcore:UpdateGateway',
            'bedrock-agentcore:DeleteGateway',
            'bedrock-agentcore:GetGateway',
            'bedrock-agentcore:ListGateways',
            // Target actions live on the gateway CR (created early) so the
            // shared provider-role policy propagates before either target CR
            // fires -- the per-target CR policy attaches ~2s before its own
            // CreateGatewayTarget call, which races IAM eventual consistency.
            'bedrock-agentcore:CreateGatewayTarget',
            'bedrock-agentcore:DeleteGatewayTarget',
            'bedrock-agentcore:GetGatewayTarget',
            'bedrock-agentcore:ListGatewayTargets',
            // Harness/runtime/endpoint actions ALSO live here (early-attached
            // gateway CR) for the same reason: the per-harness CR policy lands
            // ~2s before its CreateHarness call and loses the IAM propagation
            // race. Putting them on the long-running gateway CR guarantees
            // propagation before any harness CR fires.
            'bedrock-agentcore:CreateHarness',
            'bedrock-agentcore:UpdateHarness',
            'bedrock-agentcore:DeleteHarness',
            'bedrock-agentcore:GetHarness',
            'bedrock-agentcore:ListHarnesses',
            'bedrock-agentcore:CreateAgentRuntime',
            'bedrock-agentcore:UpdateAgentRuntime',
            'bedrock-agentcore:DeleteAgentRuntime',
            'bedrock-agentcore:GetAgentRuntime',
            'bedrock-agentcore:ListAgentRuntimes',
            'bedrock-agentcore:CreateAgentRuntimeEndpoint',
            'bedrock-agentcore:DeleteAgentRuntimeEndpoint',
            'bedrock-agentcore:GetAgentRuntimeEndpoint',
            'bedrock-agentcore:ListAgentRuntimeEndpoints',
            'bedrock-agentcore:CreateWorkloadIdentity',
            'bedrock-agentcore:DeleteWorkloadIdentity',
            'bedrock-agentcore:GetWorkloadIdentity',
            'bedrock-agentcore:ListWorkloadIdentities',
            // CreateHarness provisions a managed AgentCore Memory by default
            // (harness-memory.html "Managed memory (default)") -- the caller
            // (this CR provider Lambda role) must be able to Create/Get/Update/
            // Delete that memory, or CreateHarness fails async with
            // "not authorized to perform: bedrock-agentcore:CreateMemory".
            // DeleteHarness cascade-deletes the managed memory, so Delete is
            // needed for clean teardown too.
            'bedrock-agentcore:CreateMemory',
            'bedrock-agentcore:GetMemory',
            'bedrock-agentcore:UpdateMemory',
            'bedrock-agentcore:DeleteMemory',
          ],
          resources: ['*'],
        }),
        new iam.PolicyStatement({
          // PassRole for the gateway role AND every gov boundary role, so
          // CreateHarness PassRole checks pass with the early-propagated policy.
          actions: ['iam:PassRole'],
          resources: [
            gatewayRole.roleArn,
            ...GOV_BOUNDARIES.map(
              (b) => `arn:aws:iam::${this.account}:role/gov-${b}-role`,
            ),
          ],
          conditions: {
            StringEquals: { 'iam:PassedToService': 'bedrock-agentcore.amazonaws.com' },
          },
        }),
      ]),
      installLatestAwsSdk: true,
      logRetention: logs.RetentionDays.ONE_WEEK,
    });
    gatewayCr.node.addDependency(gatewayRole);

    this.govGatewayArn = gatewayCr.getResponseField('gatewayArn');
    this.govGatewayUrl = gatewayCr.getResponseField('gatewayUrl');
    this.govGatewayId = gatewayCr.getResponseField('gatewayId');
    this.govGatewayRoleArn = gatewayRole.roleArn;

    // 3. Lambda resource policies -- let the gov Gateway invoke each tool
    //    Lambda. These ADD a new statement on the GovToolsStack Lambdas.
    const orgPerm = new lambda.CfnPermission(this, 'GovOrgSearchInvokePerm', {
      action: 'lambda:InvokeFunction',
      functionName: props.orgSearchFn.functionName,
      principal: 'bedrock-agentcore.amazonaws.com',
      sourceArn: this.govGatewayArn,
      sourceAccount: this.account,
    });
    const costPerm = new lambda.CfnPermission(this, 'GovCostReportInvokePerm', {
      action: 'lambda:InvokeFunction',
      functionName: props.costReportFn.functionName,
      principal: 'bedrock-agentcore.amazonaws.com',
      sourceArn: this.govGatewayArn,
      sourceAccount: this.account,
    });
    // ★ Phase 8: audit_report Lambda도 Gateway가 호출 가능하게 resource policy 부여.
    //   단 Gateway target/Cedar는 CDK가 만들지 않음 — 동기화(gov_sync)가 승인 시 연결.
    new lambda.CfnPermission(this, 'GovAuditReportInvokePerm', {
      action: 'lambda:InvokeFunction',
      functionName: props.auditReportFn.functionName,
      principal: 'bedrock-agentcore.amazonaws.com',
      sourceArn: this.govGatewayArn,
      sourceAccount: this.account,
    });
    orgPerm.node.addDependency(gatewayCr);
    costPerm.node.addDependency(gatewayCr);

    // 4. gov Gateway targets. Cedar actions "<TargetName>___<tool>" must line up
    //    with GovPolicyStack:
    //      org-search-mcp___org_search   (permit-all)
    //      cost-report-mcp___cost_report (financial-only)
    const orgTargetCr = this.makeTargetCr({
      id: 'GovOrgSearchTarget',
      logicalName: 'org-search-mcp',
      description: 'Org-wide document search (gov Gateway target; permit-all via Cedar).',
      lambdaArn: props.orgSearchFn.functionArn,
      toolSchema: {
        name: 'org_search',
        description: 'Search org-wide documents/handbook. Returns top hits.',
        inputSchema: {
          type: 'object',
          properties: {
            query: { type: 'string', description: 'Free-text query.' },
            size: { type: 'integer', description: 'Max hits (default 3).' },
          },
          required: ['query'],
        },
      },
    });
    orgTargetCr.node.addDependency(orgPerm);

    const costTargetCr = this.makeTargetCr({
      id: 'GovCostReportTarget',
      logicalName: 'cost-report-mcp',
      description: 'Cloud cost report (gov Gateway target; financial-only via Cedar).',
      lambdaArn: props.costReportFn.functionArn,
      toolSchema: {
        name: 'cost_report',
        description: 'Return the cloud cost report (by service). Financial boundary only.',
        inputSchema: {
          type: 'object',
          properties: {
            granularity: {
              type: 'string',
              description: 'MONTHLY or DAILY (default MONTHLY).',
            },
          },
          required: [],
        },
      },
    });
    costTargetCr.node.addDependency(costPerm);
    costTargetCr.node.addDependency(orgTargetCr);

    this.govOrgSearchTargetId = orgTargetCr.getResponseField('targetId');
    this.govCostReportTargetId = costTargetCr.getResponseField('targetId');

    // 5. Per-boundary gov harness -- each with its OWN execution role. The role
    //    ARN is the Cedar IamEntity principal in GovPolicyStack, so boundaries
    //    must NOT share a role.
    this.govBoundaryRoleArns = {} as Record<GovBoundary, string>;
    const sourceArnAllAgentCore = `arn:aws:bedrock-agentcore:${this.region}:${this.account}:*`;

    for (const boundary of GOV_BOUNDARIES) {
      const role = new iam.Role(this, `GovRole-${boundary}`, {
        roleName: `gov-${boundary}-role`,
        description: `gov ${boundary} harness execution role -- Cedar IamEntity principal.`,
        assumedBy: new iam.ServicePrincipal('bedrock-agentcore.amazonaws.com', {
          conditions: {
            ArnLike: { 'aws:SourceArn': sourceArnAllAgentCore },
            StringEquals: { 'aws:SourceAccount': this.account },
          },
        }),
      });
      this.govBoundaryRoleArns[boundary] = role.roleArn;

      new iam.Policy(this, `GovRuntimePolicy-${boundary}`, {
        policyName: `gov-${boundary}-runtime-policy`,
        roles: [role],
        statements: [
          new iam.PolicyStatement({
            actions: [
              'bedrock-agentcore:InvokeGateway',
              'bedrock-agentcore:CallTool',
              'bedrock-agentcore:GetGateway',
              'bedrock-agentcore:ListGatewayTargets',
            ],
            resources: [this.govGatewayArn],
          }),
          new iam.PolicyStatement({
            actions: ['bedrock:InvokeModel', 'bedrock:InvokeModelWithResponseStream'],
            // modelId is now a cross-region inference profile (us.*), so grant
            // the profile AND the underlying foundation models in every region
            // the us. profile may route to (us-east-1/2, us-west-2). The old
            // `foundation-model/${modelId}` ARN was malformed once modelId became
            // an inference-profile id.
            resources: [
              `arn:aws:bedrock:${this.region}:${this.account}:inference-profile/*`,
              'arn:aws:bedrock:us-east-1::foundation-model/*',
              'arn:aws:bedrock:us-east-2::foundation-model/*',
              'arn:aws:bedrock:us-west-2::foundation-model/*',
            ],
          }),
          new iam.PolicyStatement({
            actions: [
              'logs:CreateLogGroup',
              'logs:CreateLogStream',
              'logs:PutLogEvents',
              'logs:DescribeLogStreams',
              'logs:DescribeLogGroups',
            ],
            resources: [
              `arn:aws:logs:${this.region}:${this.account}:log-group:/aws/bedrock-agentcore/*`,
              `arn:aws:logs:${this.region}:${this.account}:log-group:*`,
            ],
          }),
          // ★ Observability: harness가 OTEL span을 X-Ray(Transaction Search)로 emit하려면
          // 실행역할에 xray 쓰기 권한 필수. 이게 없으면 runtime-logs는 나오지만
          // otel-rt-logs(span)가 안 올라가 aws/spans 색인 0 → batch evaluation 불가.
          // (harness-security.html "Sample execution role policy" XRayTracingAccess 블록)
          new iam.PolicyStatement({
            sid: 'XRayTracingAccess',
            actions: [
              'xray:PutTraceSegments',
              'xray:PutTelemetryRecords',
              'xray:GetSamplingRules',
              'xray:GetSamplingTargets',
            ],
            resources: ['*'],
          }),
          new iam.PolicyStatement({
            sid: 'CloudWatchMetricsPublish',
            actions: ['cloudwatch:PutMetricData'],
            resources: ['*'],
            conditions: {
              StringEquals: { 'cloudwatch:namespace': 'bedrock-agentcore' },
            },
          }),
          // ★ Managed memory: at invoke time the harness reads/writes session
          // events and queries long-term memory records, so the EXECUTION role
          // (not just the create-time CR role) needs Memory data-plane access.
          // Without this, invoke_harness fails once memory is enabled.
          new iam.PolicyStatement({
            sid: 'AgentCoreMemoryAccess',
            actions: [
              'bedrock-agentcore:GetMemory',
              'bedrock-agentcore:CreateEvent',
              'bedrock-agentcore:GetEvent',
              'bedrock-agentcore:ListEvents',
              'bedrock-agentcore:DeleteEvent',
              'bedrock-agentcore:RetrieveMemoryRecords',
              'bedrock-agentcore:GetMemoryRecord',
              'bedrock-agentcore:ListMemoryRecords',
            ],
            resources: [
              `arn:aws:bedrock-agentcore:${this.region}:${this.account}:memory/*`,
            ],
          }),
        ],
      });

      const systemPromptText =
        `You are the gov assistant for the ${boundary} permission boundary. ` +
        'You reach MCP tools through a shared corporate Gateway secured by AWS IAM. ' +
        'When a tool returns an authorization error, tell the user clearly that ' +
        'this permission boundary lacks access -- do not retry or speculate about the data.';

      // outboundAuth=awsIam so the harness signs SigV4 into the AWS_IAM gov
      // Gateway -- this outbound leg carries the harness execution-role identity,
      // which is the Cedar IamEntity principal that enforces per-boundary tool ABAC.
      // Inbound (caller -> harness) is ALSO SigV4/AWS_IAM: authorizerConfiguration
      // is OMITTED below. CreateHarness has no AWS_IAM authorizer member and no
      // authorizerType field (boto3-introspected: the only authorizer member is
      // customJWTAuthorizer, and it is optional) -- absence of any authorizer IS
      // SigV4 inbound. scripts/gov_demo.py invokes with boto3 default creds (no
      // Bearer/JWT), matching this. Hard caps set for the Task 1.5 runaway-block.
      const harnessName = `gov_${boundary}_harness`;
      const harnessParams: Record<string, unknown> = {
        harnessName,
        executionRoleArn: role.roleArn,
        environment: {
          agentCoreRuntimeEnvironment: {
            networkConfiguration: { networkMode: 'PUBLIC' },
          },
        },
        environmentVariables: {
          BOUNDARY: boundary,
          BEDROCK_MODEL_ID: modelId,
          GATEWAY_URL: this.govGatewayUrl,
          LOG_LEVEL: 'INFO',
        },
        // authorizerConfiguration OMITTED -> SigV4/AWS_IAM inbound (see comment above).
        model: {
          bedrockModelConfig: {
            modelId,
            maxTokens: 4096,
            temperature: 0.2,
          },
        },
        systemPrompt: [{ text: systemPromptText }],
        tools: [
          {
            type: 'agentcore_gateway',
            name: 'gov_shared_gateway',
            config: {
              agentCoreGateway: {
                gatewayArn: this.govGatewayArn,
                outboundAuth: { awsIam: {} },
              },
            },
          },
        ],
        truncation: {
          strategy: 'sliding_window',
          config: { slidingWindow: { messagesCount: 20 } },
        },
        maxIterations: 8,
        maxTokens: 8192,
        timeoutSeconds: 90,
      };

      // UpdateHarness has NO harnessName member (boto3-introspected); every other
      // harnessParams key (executionRoleArn, environment, environmentVariables,
      // model, systemPrompt, tools, truncation, maxIterations, maxTokens,
      // timeoutSeconds) is a valid UpdateHarness input. authorizerConfiguration is
      // intentionally absent so redeploy keeps SigV4 inbound (no JWT re-attach).
      // Strip harnessName and key on the live harnessId so prompt / cap / model
      // edits actually re-apply on redeploy (otherwise silent drift).
      const { harnessName: _omitName, ...updateHarnessFields } = harnessParams;
      const updateHarnessParams: Record<string, unknown> = {
        harnessId: new PhysicalResourceIdReference(),
        ...updateHarnessFields,
      };

      const harnessCr = new AwsCustomResource(this, `GovHarness-${boundary}`, {
        onCreate: {
          service: AGENTCORE_SERVICE,
          action: 'createHarness',
          parameters: harnessParams,
          physicalResourceId: PhysicalResourceId.fromResponse('harness.harnessId'),
        },
        onUpdate: {
          service: AGENTCORE_SERVICE,
          action: 'updateHarness',
          parameters: updateHarnessParams,
          physicalResourceId: PhysicalResourceId.fromResponse('harness.harnessId'),
        },
        onDelete: {
          service: AGENTCORE_SERVICE,
          action: 'deleteHarness',
          parameters: { harnessId: new PhysicalResourceIdReference() },
          ignoreErrorCodesMatching: 'ValidationException|ResourceNotFoundException',
        },
        policy: AwsCustomResourcePolicy.fromStatements([
          new iam.PolicyStatement({
            actions: [
              'bedrock-agentcore:CreateHarness',
              'bedrock-agentcore:UpdateHarness',
              'bedrock-agentcore:DeleteHarness',
              'bedrock-agentcore:GetHarness',
              'bedrock-agentcore:ListHarnesses',
              'bedrock-agentcore:CreateAgentRuntime',
              'bedrock-agentcore:UpdateAgentRuntime',
              'bedrock-agentcore:DeleteAgentRuntime',
              'bedrock-agentcore:GetAgentRuntime',
              'bedrock-agentcore:ListAgentRuntimes',
              'bedrock-agentcore:CreateAgentRuntimeEndpoint',
              'bedrock-agentcore:DeleteAgentRuntimeEndpoint',
              'bedrock-agentcore:GetAgentRuntimeEndpoint',
              'bedrock-agentcore:ListAgentRuntimeEndpoints',
              'bedrock-agentcore:CreateWorkloadIdentity',
              'bedrock-agentcore:DeleteWorkloadIdentity',
              'bedrock-agentcore:GetWorkloadIdentity',
              'bedrock-agentcore:ListWorkloadIdentities',
              // Managed memory provisioning/teardown -- see gateway CR comment.
              'bedrock-agentcore:CreateMemory',
              'bedrock-agentcore:GetMemory',
              'bedrock-agentcore:UpdateMemory',
              'bedrock-agentcore:DeleteMemory',
            ],
            resources: ['*'],
          }),
          new iam.PolicyStatement({
            actions: ['iam:PassRole'],
            resources: [role.roleArn],
            conditions: {
              StringEquals: { 'iam:PassedToService': 'bedrock-agentcore.amazonaws.com' },
            },
          }),
        ]),
        installLatestAwsSdk: true,
        logRetention: logs.RetentionDays.ONE_WEEK,
      });
      harnessCr.node.addDependency(costTargetCr);

      new CfnOutput(this, `GovHarnessId-${boundary}`, {
        value: harnessCr.getResponseField('harness.harnessId'),
        description: `gov ${boundary} harness id`,
        exportName: `GovHarnessId-${boundary}`,
      });
      new CfnOutput(this, `GovRoleArn-${boundary}`, {
        value: role.roleArn,
        description: `gov ${boundary} role ARN -- Cedar IamEntity principal`,
        exportName: `GovRoleArn-${boundary}`,
      });
    }

    // 6. Stack-level outputs.
    new CfnOutput(this, 'GovGatewayArn', {
      value: this.govGatewayArn,
      description: 'gov shared Gateway ARN (AWS_IAM)',
      exportName: 'GovGatewayArn',
    });
    new CfnOutput(this, 'GovGatewayUrl', {
      value: this.govGatewayUrl,
      description: 'gov shared Gateway invocation URL',
      exportName: 'GovGatewayUrl',
    });
    new CfnOutput(this, 'GovGatewayId', {
      value: this.govGatewayId,
      description: 'gov shared Gateway id',
      exportName: 'GovGatewayId',
    });
    new CfnOutput(this, 'GovGatewayRoleArn', {
      value: this.govGatewayRoleArn,
      description: 'gov Gateway execution role ARN',
    });
    new CfnOutput(this, 'GovOrgSearchTargetId', {
      value: this.govOrgSearchTargetId,
      description: 'gov org-search-mcp target id',
      exportName: 'GovOrgSearchTargetId',
    });
    new CfnOutput(this, 'GovCostReportTargetId', {
      value: this.govCostReportTargetId,
      description: 'gov cost-report-mcp target id',
      exportName: 'GovCostReportTargetId',
    });
  }

  private makeTargetCr(args: {
    id: string;
    logicalName: string;
    description: string;
    lambdaArn: string;
    toolSchema: object;
  }): AwsCustomResource {
    const cr = new AwsCustomResource(this, args.id, {
      onCreate: {
        service: AGENTCORE_SERVICE,
        action: 'createGatewayTarget',
        parameters: {
          gatewayIdentifier: this.govGatewayId,
          name: args.logicalName,
          description: args.description,
          targetConfiguration: {
            mcp: {
              lambda: {
                lambdaArn: args.lambdaArn,
                toolSchema: { inlinePayload: [args.toolSchema] },
              },
            },
          },
          credentialProviderConfigurations: [
            { credentialProviderType: 'GATEWAY_IAM_ROLE' },
          ],
        },
        physicalResourceId: PhysicalResourceId.fromResponse('targetId'),
      },
      onDelete: {
        service: AGENTCORE_SERVICE,
        action: 'deleteGatewayTarget',
        parameters: {
          gatewayIdentifier: this.govGatewayId,
          targetId: new PhysicalResourceIdReference(),
        },
        ignoreErrorCodesMatching: 'ValidationException|ResourceNotFoundException',
      },
      policy: AwsCustomResourcePolicy.fromStatements([
        new iam.PolicyStatement({
          actions: [
            'bedrock-agentcore:CreateGatewayTarget',
            'bedrock-agentcore:DeleteGatewayTarget',
            'bedrock-agentcore:GetGatewayTarget',
            'bedrock-agentcore:ListGatewayTargets',
          ],
          resources: ['*'],
        }),
      ]),
      installLatestAwsSdk: true,
      logRetention: logs.RetentionDays.ONE_WEEK,
    });
    return cr;
  }
}
