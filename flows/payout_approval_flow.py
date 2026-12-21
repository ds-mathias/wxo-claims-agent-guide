"""E9: human approval for payouts above 5000 GBP (rule R3).

The approval goes to a named supervisor, never to the customer in the chat: set
NW_SUPERVISOR_USER_ID to the supervisor's Orchestrate user ID when you import the flow
(`make import SUPERVISOR=<user id>`). The flow first opens a review, so the claim is on a
handler's list while it waits, then passes the decision to issue_approved_payout, which
pays only if the supervisor approved and recomputes the amount from the claim and policy.
A rejected payout leaves the claim with the handler.
"""
import os
from pydantic import BaseModel
from ibm_watsonx_orchestrate.flow_builder.flows import Flow, flow, START, END
from ibm_watsonx_orchestrate.flow_builder.types import UserAssignmentPolicy
from claims_tools import issue_approved_payout, flag_for_review

# The supervisor's IBMid without the "IBMid-" prefix (IBM Cloud > Manage > Access (IAM) >
# Users shows "IBMid-69600078BJ"; the flow takes "69600078BJ"). An ID the platform can't
# resolve assigns the form to nobody, and the chat that started the flow answers it.
SUPERVISOR = os.environ.get("NW_SUPERVISOR_USER_ID", "").removeprefix("IBMid-")


class ApprovalIn(BaseModel):
    claim_id: str
    reason: str


class ApprovalOut(BaseModel):
    approved: bool


@flow(name="payout_approval_flow",
      description="Asks a claims supervisor to approve a payout above 5000 GBP, then pays or declines.",
      input_schema=ApprovalIn, output_schema=ApprovalOut)
def build_payout_approval_flow(aflow: Flow) -> Flow:
    if not SUPERVISOR:
        raise SystemExit("Set NW_SUPERVISOR_USER_ID: the approval must go to a supervisor, not the customer.")
    hold = aflow.tool(flag_for_review, name="hold_for_approval")
    hold.map_input("reason", "'Awaiting supervisor approval: ' + flow.input.reason")

    review = aflow.userflow(name="supervisor_review", label="Approve payout for {flow.input.claim_id}?")
    review.assign_to(UserAssignmentPolicy.USER, assignees=f'["{SUPERVISOR}"]')
    ask = review.activity(name="approve_decision")
    ask.boolean_input_field(name="approved", label="Approve this payout?",
                            true_label="Approve", false_label="Reject", required=True)
    review.edge(START, ask)
    review.edge(ask, END)

    pay = aflow.tool(issue_approved_payout)
    pay.map_input("claim_id", "flow.input.claim_id")
    pay.map_input("approved", "flow.supervisor_review.output.value")   # tool code refuses unless True

    aflow.sequence(START, hold, review, pay, END)
    aflow.map_output("approved", "flow.supervisor_review.output.value == True")
    return aflow
