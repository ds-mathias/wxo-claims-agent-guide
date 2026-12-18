"""E9: human approval for payouts above 5000 GBP (rule R3)."""
from pydantic import BaseModel
from ibm_watsonx_orchestrate.flow_builder.flows import Flow, flow, START, END
from claims_tools import issue_approved_payout, flag_for_review


class ApprovalIn(BaseModel):
    claim_id: str
    amount_gbp: float
    reason: str


class ApprovalOut(BaseModel):
    approved: bool


@flow(name="payout_approval_flow",
      description="Asks a claims supervisor to approve a payout above 5000 GBP, then pays or declines.",
      input_schema=ApprovalIn, output_schema=ApprovalOut)
def build_payout_approval_flow(aflow: Flow) -> Flow:
    review = aflow.userflow(name="supervisor_review", label="Approve payout for {flow.input.claim_id}?")
    ask = review.activity(name="approve_decision")
    ask.boolean_input_field(name="approved", label="Approve this payout?",
                            true_label="Approve", false_label="Reject", required=True)
    review.edge(START, ask)
    review.edge(ask, END)

    pay = aflow.tool(issue_approved_payout)
    rejected = aflow.tool(flag_for_review, name="payout_rejected")
    rejected.map_input("reason", "'Supervisor rejected the payout'")

    aflow.edge(START, review)
    decision = aflow.conditions()
    aflow.edge(review, decision)
    # Accessor form flow["<userflow>"]["<activity>"].output.value: ADK 2.20 flow_builder/masking_utils.py:242
    # and docs user_activities_node.md:508; confirm once in the flow UI.
    decision.condition(to_node=pay, expression='flow["supervisor_review"]["approve_decision"].output.value == True')
    decision.condition(to_node=rejected, default=True)
    aflow.edge(pay, END)
    aflow.edge(rejected, END)
    return aflow