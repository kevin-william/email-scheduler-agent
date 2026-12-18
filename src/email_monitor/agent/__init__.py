"""LangChain agent tools and security guardrails."""

from email_monitor.agent.chains import (
    EmailTriageResult,
    TriageIntent,
    TriageParseError,
    build_triage_chain,
    triage_email,
)
from email_monitor.agent.context import ToolContext
from email_monitor.agent.graph import (
    AgentOutcome,
    AgentStatus,
    build_scheduling_graph,
    run_scheduling_agent,
)
from email_monitor.agent.llm import (
    LLMConfigurationError,
    build_chat_model,
    fetch_google_models,
    fetch_llm_models,
    fetch_opencode_models,
)
from email_monitor.agent.security import PromptInjectionToolError, record_prompt_injection
from email_monitor.agent.tools import (
    UncertainScheduleToolError,
    build_book_appointment_tool,
    build_cancel_appointment_tool,
    build_find_client_tool,
    build_list_available_slots_tool,
    build_list_my_appointments_tool,
    build_register_client_tool,
    build_reschedule_appointment_tool,
    build_scheduling_tools,
)

__all__ = [
    "AgentOutcome",
    "AgentStatus",
    "EmailTriageResult",
    "LLMConfigurationError",
    "PromptInjectionToolError",
    "ToolContext",
    "TriageIntent",
    "TriageParseError",
    "UncertainScheduleToolError",
    "build_book_appointment_tool",
    "build_cancel_appointment_tool",
    "build_chat_model",
    "build_find_client_tool",
    "build_list_available_slots_tool",
    "build_list_my_appointments_tool",
    "build_register_client_tool",
    "build_reschedule_appointment_tool",
    "build_scheduling_graph",
    "build_scheduling_tools",
    "build_triage_chain",
    "fetch_google_models",
    "fetch_llm_models",
    "fetch_opencode_models",
    "record_prompt_injection",
    "run_scheduling_agent",
    "triage_email",
]
