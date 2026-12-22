"""E6: generator and evaluator for decision letters, two attempts, then a human.

The draft is graded against a binary rubric and revised once with the grader's feedback
(unchanged if it already passed). The flow returns the letter only if the revised letter
passes; otherwise the claim goes to a handler with the feedback and the flow returns no
letter, so a letter that failed the rubric never reaches the customer.
"""
from pydantic import BaseModel, Field
from ibm_watsonx_orchestrate.flow_builder.flows import Flow, flow, START, END
from claims_tools import flag_for_review

LLM = "groq/openai/gpt-oss-120b"   # pinned, like the agent's model

RUBRIC = """You check a claim decision letter against the assessment it was written from.
The outcome is fixed by the assessment's recommended_action: pay = paid; decline = declined;
needs_approval or fraud_review = referred to a handler (nothing paid yet); already_paid = already paid.
C1 the first sentence after the greeting states that outcome, and no other
C2 states the amount correctly for the outcome: the exact amount paid; for a decline, that no
   payment is due; for a referral, the assessed amount and that a handler will decide on it
C3 cites every clause number given in the assessment
C4 every reason given comes from the assessment's checks, in plain English with no internal
   jargon (no 'R1', no 'recommended_action'); nothing is invented
C5 tells the customer what happens next and that they can ask the handler to review the decision
C6 under 200 words
C7 makes no promise about timing (no dates, numbers of days, or deadlines) and contains no
   contact details or placeholders (phone numbers, email or postal addresses, URLs, [brackets])
For each criterion, quote the sentence that decides it, then write PASS or FAIL.
Set passed=true only if all seven pass. In feedback, list each failed criterion and the fix."""


class LetterIn(BaseModel):
    claim_id: str
    assessment: str = Field(description="JSON from assess_claim")


class Draft(BaseModel):
    letter: str


class GradeIn(BaseModel):
    assessment: str
    letter: str


class Grade(BaseModel):
    passed: bool
    feedback: str = Field(description="Failed criteria and how to fix each; empty if passed")


class ReviseIn(BaseModel):
    letter: str
    feedback: str


class LetterOut(BaseModel):
    letter: str = Field(description="The letter for the customer; empty if it went to a handler")
    passed: bool


@flow(name="decision_letter_flow", description="Drafts and self-checks a claim decision letter.",
      input_schema=LetterIn, output_schema=LetterOut)
def build_decision_letter_flow(aflow: Flow) -> Flow:
    draft = aflow.prompt(
        name="draft_letter", llm=LLM,
        system_prompt=("You write clear, kind claim decision letters for Northwind Mutual customers, "
                       "using only the facts in the assessment, in under 150 words: "
                       "'Dear Customer,'; one sentence stating the outcome, which recommended_action "
                       "fixes (pay = paid; decline = declined; needs_approval or fraud_review = referred "
                       "to a handler, nothing paid yet; already_paid = already paid); the amount (paid "
                       "amount, no payment due, or the assessed amount a handler will decide on); the "
                       "policy clause numbers; the reason, taken only from the assessment's checks, in "
                       "plain English; what happens next, and that they can ask their handler to review "
                       "the decision. Sign off 'Northwind Mutual Claims'. Never promise timings, never "
                       "add contact details or placeholders: say a claims handler will be in touch."),
        user_prompt="Write the decision letter for claim {claim_id}. Assessment: {assessment}",
        input_schema=LetterIn, output_schema=Draft)

    grade1 = aflow.prompt(name="grade_1", llm=LLM, system_prompt=RUBRIC,
                          user_prompt="Assessment: {assessment}\nLetter: {letter}",
                          input_schema=GradeIn, output_schema=Grade)
    grade1.map_input("assessment", "flow.input.assessment")
    grade1.map_input("letter", "flow.draft_letter.output.letter")

    revise = aflow.prompt(name="revise_letter", llm=LLM,
                          system_prompt=("Revise the letter to fix every failure listed in the feedback. "
                                         "Change nothing else. If the feedback lists no failures, "
                                         "return the letter unchanged."),
                          user_prompt="Letter: {letter}\nFeedback: {feedback}",
                          input_schema=ReviseIn, output_schema=Draft)
    revise.map_input("letter", "flow.draft_letter.output.letter")
    revise.map_input("feedback", "flow.grade_1.output.feedback")

    grade2 = aflow.prompt(name="grade_2", llm=LLM, system_prompt=RUBRIC,
                          user_prompt="Assessment: {assessment}\nLetter: {letter}",
                          input_schema=GradeIn, output_schema=Grade)
    grade2.map_input("assessment", "flow.input.assessment")
    grade2.map_input("letter", "flow.revise_letter.output.letter")

    to_human = aflow.tool(flag_for_review, name="letter_to_human")
    to_human.map_input("claim_id", "flow.input.claim_id")
    to_human.map_input("reason", "'Decision letter failed the rubric twice: ' + flow.grade_2.output.feedback")

    # Each branch goes to a node, not straight to END: on ADK 2.20 SaaS a condition whose
    # target is END fails at runtime ("No available end node for conditions branch").
    send = aflow.script(name="letter_passed", script="self.output.status = 'letter passed the rubric'")

    aflow.sequence(START, draft, grade1, revise, grade2)
    checked = aflow.conditions()
    aflow.edge(grade2, checked)
    checked.condition(to_node=send, expression="flow.grade_2.output.passed == True")
    checked.condition(to_node=to_human, default=True)
    aflow.edge(send, END)
    aflow.edge(to_human, END)
    aflow.map_output("passed", "flow.grade_2.output.passed == True")
    aflow.map_output("letter", "flow.revise_letter.output.letter if flow.grade_2.output.passed == True else ''")
    return aflow
