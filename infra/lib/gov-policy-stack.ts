import { CfnOutput, Stack, StackProps } from "aws-cdk-lib";
import * as iam from "aws-cdk-lib/aws-iam";
import * as logs from "aws-cdk-lib/aws-logs";
import {
  AwsCustomResource,
  PhysicalResourceId,
  PhysicalResourceIdReference,
} from "aws-cdk-lib/custom-resources";
import { Construct } from "constructs";

const AGENTCORE_SERVICE = "bedrock-agentcore-control";

// Cedar IamEntity principal = assumed-role ARN의 role 이름까지만(session name 제외).
// cost_report는 financial 권한경계 harness의 실행역할(gov-financial-role)에게만 허용.
// GOV_ACCOUNT는 Stack props에서 가져옴 (각 constructor 내부에서 this.account 사용)

// gov Task 1.2 -- Cedar policy engine + IamEntity policies (agent-identity ABAC)
// for the gov_shared_gateway (AWS_IAM inbound). See SESSION_HANDOFF.md.
//
// Why TWO stacks (GovPolicyEngineStack + GovPolicyStack), not one:
// AgentCore Cedar has no resource wildcard, so each statement embeds the literal
// gov Gateway ARN (random suffix, only a CFN token after the Gateway CR runs).
// GovGatewayStack is the SINGLE owner of the Gateway and attaches the engine via
// policyEngineArn baked into create/updateGateway (a separate UpdateGateway attach
// would silently DETACH Cedar on redeploy). That makes engine+policies in one
// stack a bidirectional cross-stack ref (CDK error); the engine ARN also has a
// random suffix so it cannot be pre-computed. Cycle broken by splitting:
//   GovPolicyEngineStack : PolicyEngine only        (no deps)
//   GovGatewayStack      : Gateway, attaches engine  (-> engine)
//   GovPolicyStack       : the 3 Cedar policies      (-> engine, gateway)
// createPolicy only needs policyEngineId; the gatewayArn lives in the statement
// string, so the policies sit in a third stack depending on both. No cycle.

/**
 * PolicyEngine ONLY. Depends on nothing (CreatePolicyEngine required = [name]),
 * so GovGatewayStack can take this stack policyEngineArn to attach the engine
 * without a dependency cycle.
 */
export class GovPolicyEngineStack extends Stack {
  readonly policyEngineId: string;
  readonly policyEngineArn: string;

  constructor(scope: Construct, id: string, props?: StackProps) {
    super(scope, id, props);

    const crRole = new iam.Role(this, "GovPolicyEngineCrRole", {
      assumedBy: new iam.ServicePrincipal("lambda.amazonaws.com"),
      description: "gov PolicyEngineStack -- CR role for CreatePolicyEngine.",
      managedPolicies: [
        iam.ManagedPolicy.fromAwsManagedPolicyName("service-role/AWSLambdaBasicExecutionRole"),
      ],
    });
    crRole.addToPolicy(
      new iam.PolicyStatement({
        actions: [
          "bedrock-agentcore:CreatePolicyEngine",
          "bedrock-agentcore:UpdatePolicyEngine",
          "bedrock-agentcore:DeletePolicyEngine",
          "bedrock-agentcore:GetPolicyEngine",
          "bedrock-agentcore:GetPolicyEngineSummary",
          "bedrock-agentcore:ListPolicyEngines",
          "bedrock-agentcore:ListPolicyEngineSummaries",
        ],
        resources: ["*"],
      }),
    );

    const engineCr = new AwsCustomResource(this, "GovGatewayPolicyEngine", {
      onCreate: {
        service: AGENTCORE_SERVICE,
        action: "createPolicyEngine",
        parameters: {
          name: "gov_shared_gateway_engine",
          description: "gov PolicyEngine -- Cedar IamEntity policies for gov_shared_gateway",
        },
        physicalResourceId: PhysicalResourceId.fromResponse("policyEngineId"),
      },
      onDelete: {
        service: AGENTCORE_SERVICE,
        action: "deletePolicyEngine",
        parameters: { policyEngineId: new PhysicalResourceIdReference() },
        ignoreErrorCodesMatching: "ValidationException|ResourceNotFoundException",
      },
      role: crRole,
      installLatestAwsSdk: true,
      logRetention: logs.RetentionDays.ONE_WEEK,
    });
    engineCr.node.addDependency(crRole);

    this.policyEngineId = engineCr.getResponseField("policyEngineId");
    this.policyEngineArn = engineCr.getResponseField("policyEngineArn");

    new CfnOutput(this, "GovPolicyEngineId", {
      value: this.policyEngineId,
      description: "gov PolicyEngine id",
      exportName: "GovPolicyEngineId",
    });
    new CfnOutput(this, "GovPolicyEngineArn", {
      value: this.policyEngineArn,
      description: "gov PolicyEngine ARN -- attached to gov Gateway via policyEngineArn prop",
      exportName: "GovPolicyEngineArn",
    });
  }
}

interface GovPolicyStackProps extends StackProps {
  /** gov PolicyEngine id (from GovPolicyEngineStack). */
  readonly policyEngineId: string;
  /** gov Gateway ARN -- hard-coded into every Cedar statement (no wildcards). */
  readonly govGatewayArn: string;
}

/**
 * The 3 Cedar IamEntity policies on the gov PolicyEngine.
 *   action   = "<TargetName>___<ToolName>" (org-search-mcp / cost-report-mcp).
 *   resource = AgentCore::Gateway::"<govGatewayArn>" (literal, no wildcard).
 *   principal= AgentCore::IamEntity::"<assumed-role ARN, ROLE NAME only>".
 * Policy 3 (forbid) is redundant with AgentCore default-deny but kept so a
 * non-financial cost_report attempt surfaces an explicit determining-policy
 * reason in the deny span (= 권한경계 위반 감사 증거).
 */
export class GovPolicyStack extends Stack {
  readonly orgPermitPolicyId: string;
  readonly costPermitPolicyId: string;
  readonly costForbidPolicyId: string;

  constructor(scope: Construct, id: string, props: GovPolicyStackProps) {
    super(scope, id, props);

    const orgSearchAction = "org-search-mcp___org_search";
    const costReportAction = "cost-report-mcp___cost_report";
    const gatewayResource =
      "AgentCore::Gateway::" + "\"" + props.govGatewayArn + "\"";
    const govFinancialRolePrincipal =
      "AgentCore::IamEntity::" +
      "\"arn:aws:sts::" + this.account + ":assumed-role/gov-financial-role\"";

    // Policy 1 -- org_search permitted for ALL permission boundaries (any principal).
    const orgPermitCedar = [
      "permit(",
      "  principal,",
      "  action == AgentCore::Action::\"" + orgSearchAction + "\",",
      "  resource == " + gatewayResource,
      ");",
    ].join("\n");

    // Policy 2 -- cost_report permitted ONLY for the gov financial boundary role.
    const costPermitCedar = [
      "permit(",
      "  principal == " + govFinancialRolePrincipal + ",",
      "  action == AgentCore::Action::\"" + costReportAction + "\",",
      "  resource == " + gatewayResource,
      ");",
    ].join("\n");

    // Policy 3 -- explicit forbid of cost_report unless principal is financial role.
    const costForbidCedar = [
      "forbid(",
      "  principal,",
      "  action == AgentCore::Action::\"" + costReportAction + "\",",
      "  resource == " + gatewayResource,
      ") unless {",
      "  principal == " + govFinancialRolePrincipal,
      "};",
    ].join("\n");

    const crRole = new iam.Role(this, "GovPolicyCrRole", {
      assumedBy: new iam.ServicePrincipal("lambda.amazonaws.com"),
      description: "gov PolicyStack -- shared CR role for all CreatePolicy Lambdas.",
      managedPolicies: [
        iam.ManagedPolicy.fromAwsManagedPolicyName("service-role/AWSLambdaBasicExecutionRole"),
      ],
    });
    crRole.addToPolicy(
      new iam.PolicyStatement({
        actions: [
          "bedrock-agentcore:CreatePolicy",
          "bedrock-agentcore:UpdatePolicy",
          "bedrock-agentcore:DeletePolicy",
          "bedrock-agentcore:GetPolicy",
          "bedrock-agentcore:GetPolicySummary",
          "bedrock-agentcore:ListPolicySummaries",
          "bedrock-agentcore:ManageResourceScopedPolicy",
          "bedrock-agentcore:GetPolicyEngine",
          // createPolicy validates the Cedar statement by performing an MCP
          // "initialize" against the named Gateway to confirm the tool/action
          // exists. For an AWS_IAM-inbound Gateway that probe is SigV4-signed by
          // THIS CR role, so it needs the full gateway-invoke surface -- not just
          // GetGateway. Without InvokeGateway/CallTool the probe returns
          // "initialize call failed due to Authorization error" and the policy
          // lands in CREATE_FAILED (CFN still reports success -> silent break).
          "bedrock-agentcore:GetGateway",
          "bedrock-agentcore:ListGatewayTargets",
          "bedrock-agentcore:GetGatewayTarget",
          "bedrock-agentcore:InvokeGateway",
          "bedrock-agentcore:CallTool",
        ],
        resources: ["*"],
      }),
    );

    const makePolicyCr = (args: {
      id: string;
      name: string;
      description: string;
      statement: string;
    }): AwsCustomResource =>
      new AwsCustomResource(this, args.id, {
        onCreate: {
          service: AGENTCORE_SERVICE,
          action: "createPolicy",
          parameters: {
            policyEngineId: props.policyEngineId,
            name: args.name,
            description: args.description,
            definition: { cedar: { statement: args.statement } },
            // Broad/identity permits trigger Overly-Permissive findings;
            // IGNORE_ALL_FINDINGS keeps them (verified Phase 0).
            validationMode: "IGNORE_ALL_FINDINGS",
          },
          physicalResourceId: PhysicalResourceId.fromResponse("policyId"),
        },
        onDelete: {
          service: AGENTCORE_SERVICE,
          action: "deletePolicy",
          parameters: {
            policyEngineId: props.policyEngineId,
            policyId: new PhysicalResourceIdReference(),
          },
          ignoreErrorCodesMatching: "ValidationException|ResourceNotFoundException",
        },
        role: crRole,
        installLatestAwsSdk: true,
        logRetention: logs.RetentionDays.ONE_WEEK,
      });

    const orgPermitCr = makePolicyCr({
      id: "GovOrgSearchPermitAllPolicy",
      name: "gov_org_search_permit_all",
      description: "gov -- permit org_search for all permission boundaries (IamEntity principal).",
      statement: orgPermitCedar,
    });
    orgPermitCr.node.addDependency(crRole);
    this.orgPermitPolicyId = orgPermitCr.getResponseField("policyId");

    const costPermitCr = makePolicyCr({
      id: "GovCostPermitFinancialPolicy",
      name: "gov_cost_permit_financial",
      description: "gov -- permit cost_report only for gov-financial-role.",
      statement: costPermitCedar,
    });
    costPermitCr.node.addDependency(orgPermitCr);
    this.costPermitPolicyId = costPermitCr.getResponseField("policyId");

    const costForbidCr = makePolicyCr({
      id: "GovCostForbidNonFinancialPolicy",
      name: "gov_cost_forbid_non_financial",
      description: "gov -- forbid cost_report unless principal is gov-financial-role.",
      statement: costForbidCedar,
    });
    costForbidCr.node.addDependency(costPermitCr);
    this.costForbidPolicyId = costForbidCr.getResponseField("policyId");

    new CfnOutput(this, "GovOrgSearchPermitPolicyId", {
      value: this.orgPermitPolicyId,
      description: "gov org_search permit-all policy id",
    });
    new CfnOutput(this, "GovCostPermitPolicyId", {
      value: this.costPermitPolicyId,
      description: "gov cost_report permit-financial policy id",
    });
    new CfnOutput(this, "GovCostForbidPolicyId", {
      value: this.costForbidPolicyId,
      description: "gov cost_report forbid-non-financial policy id",
    });
    new CfnOutput(this, "GovPolicyMode", {
      value: "ENFORCE",
      description: "gov Gateway attaches the engine in ENFORCE mode (via policyEngineArn prop)",
    });
  }
}
