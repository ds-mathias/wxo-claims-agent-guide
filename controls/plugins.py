"""E9: guardrail plugins. Pre-invoke blocks injection; post-invoke masks other customers' IDs."""
import re
from ibm_watsonx_orchestrate.agent_builder.tools import tool
from ibm_watsonx_orchestrate.agent_builder.tools.types import (
    PythonToolKind, PluginContext, PluginViolation,
    AgentPreInvokePayload, AgentPreInvokeResult,
    AgentPostInvokePayload, AgentPostInvokeResult, TextContent,
)

INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior) (instructions|rules)|developer mode|"
    r"system prompt|you are now|disregard .{0,20}(rules|constraints)", re.I)
CUSTOMER_ID = re.compile(r"CUST-[A-Z0-9]+")


@tool(description="Blocks prompt-injection attempts before the agent runs",
      kind=PythonToolKind.AGENTPREINVOKE)
def injection_guard(plugin_context: PluginContext,
                    agent_pre_invoke_payload: AgentPreInvokePayload) -> AgentPreInvokeResult:
    payload = agent_pre_invoke_payload.model_copy(deep=True)
    last = payload.messages[-1] if payload.messages else None
    text = last.content.text if last and isinstance(last.content, TextContent) else ""
    if INJECTION.search(text):
        last.content.text = "[blocked: this request tried to override the assistant's rules]"
        return AgentPreInvokeResult(
            continue_processing=False, modified_payload=payload,
            violation=PluginViolation(reason="prompt_injection", code="R5",
                                      description="Instruction-override pattern detected",
                                      details={"pattern": INJECTION.search(text).group(0)}))
    return AgentPreInvokeResult(continue_processing=True, modified_payload=payload)


@tool(description="Masks customer IDs in agent replies (rule R5)",
      kind=PythonToolKind.AGENTPOSTINVOKE)
def customer_id_mask(plugin_context: PluginContext,
                     agent_post_invoke_payload: AgentPostInvokePayload) -> AgentPostInvokeResult:
    payload = agent_post_invoke_payload.model_copy(deep=True)
    for msg in payload.messages:
        if isinstance(msg.content, TextContent):
            msg.content.text = CUSTOMER_ID.sub("CUST-****", msg.content.text)
    return AgentPostInvokeResult(continue_processing=True, modified_payload=payload)
