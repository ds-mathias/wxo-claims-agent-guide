"""E6: generator and evaluator, unrolled to two attempts, then a human."""
from pydantic import BaseModel, Field
from ibm_watsonx_orchestrate.flow_builder.flows import Flow, flow, START, END
from claims_tools import flag_for_review

RUBRIC = """Grade the letter. Each criterion is pass or fail:
C1 states the outcome (paid, declined, referred) in the first sentence
C2 states the exact amount, or says no payment is due
C3 cites every clause number given in the assessment
C4 gives the reason in plain English with no internal jargon (no 'R1', no 'recommended_action')
C5 tells the customer what happens next and how to appeal
C6 under 200 words
Return passed=true only if all six pass, and list failed criteria with a fix for each."""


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


@flow(name="decision_letter_flow", description="Drafts and self-checks a claim decision letter.",
      input_schema=LetterIn, output_schema=Draft)
def build_decision_letter_flow(aflow: Flow) -> Flow:
    draft = aflow.prompt(
        name="draft_letter",
        system_prompt="You write clear, kind claim decision letters for Northwind Mutual customers.",
        user_prompt="Write the decision letter for claim {claim_id}. Assessment: {assessment}",
        input_schema=LetterIn, output_schema=Draft)

    grade1 = aflow.prompt(name="grade_1", system_prompt=RUBRIC,
                          user_prompt="Assessment: {assessment}\nLetter: {letter}",
                          input_schema=GradeIn, output_schema=Grade)
    grade1.map_input("assessment", "flow.input.assessment")
    grade1.map_input("letter", "flow.draft_letter.output.letter")

    revise = aflow.prompt(name="revise_letter",
                          system_prompt="Revise the letter to fix every listed failure. Change nothing else.",
                          user_prompt="Letter: {letter}\nFeedback: {feedback}",
                          input_schema=ReviseIn, output_schema=Draft)
    revise.map_input("letter", "flow.draft_letter.output.letter")
    revise.map_input("feedback", "flow.grade_1.output.feedback")

    grade2 = aflow.prompt(name="grade_2", system_prompt=RUBRIC,
                          user_prompt="Assessment: {assessment}\nLetter: {letter}",
                          input_schema=GradeIn, output_schema=Grade)
    grade2.map_input("assessment", "flow.input.assessment")
    grade2.map_input("letter", "flow.revise_letter.output.letter")

    to_human = aflow.tool(flag_for_review, name="letter_to_human")
    to_human.map_input("claim_id", "flow.input.claim_id")
    to_human.map_input("reason", "'Letter failed the rubric twice: ' + flow.grade_2.output.feedback")

    aflow.edge(START, draft)
    aflow.edge(draft, grade1)
    first = aflow.conditions()
    aflow.edge(grade1, first)
    first.condition(to_node=END, expression="flow.grade_1.output.passed == True")
    first.condition(to_node=revise, default=True)
    aflow.edge(revise, grade2)
    second = aflow.conditions()
    aflow.edge(grade2, second)
    second.condition(to_node=END, expression="flow.grade_2.output.passed == True")
    second.condition(to_node=to_human, default=True)
    aflow.edge(to_human, END)
    return aflow
