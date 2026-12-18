"""E1: the deterministic version of claim handling."""
from pydantic import BaseModel, Field
from ibm_watsonx_orchestrate.flow_builder.flows import Flow, flow, START, END
from claims_tools import check_coverage, calculate_payout, issue_payout, flag_for_review


class ClaimIn(BaseModel):
    claim_id: str = Field(description="Claim reference such as CLM-1001")


class Decision(BaseModel):
    outcome: str


@flow(name="claim_intake_flow",
      description="Checks cover, calculates the payout and pays or escalates a claim.",
      input_schema=ClaimIn, output_schema=Decision)
def build_claim_intake_flow(aflow: Flow) -> Flow:
    coverage = aflow.tool(check_coverage)
    payout = aflow.tool(calculate_payout)
    pay = aflow.tool(issue_payout)
    pay.map_input("amount_gbp", "flow.calculate_payout.output.amount_gbp")
    escalate = aflow.tool(flag_for_review, name="escalate_approval")
    escalate.map_input("reason", "'Payout above 5000 GBP needs approval (R3)'")
    decline = aflow.tool(flag_for_review, name="decline_not_covered")
    decline.map_input("reason", "'Incident outside policy period (R1)'")

    aflow.edge(START, coverage)
    covered = aflow.conditions()
    covered.condition(to_node=payout, expression="flow.check_coverage.output.covered == True")
    covered.condition(to_node=decline, default=True)
    aflow.edge(coverage, covered)

    approval = aflow.conditions()
    approval.condition(to_node=escalate,
                       expression="flow.calculate_payout.output.needs_human_approval == True")
    approval.condition(to_node=pay, default=True)
    aflow.edge(payout, approval)

    for node in (pay, escalate, decline):
        aflow.edge(node, END)
    return aflow
