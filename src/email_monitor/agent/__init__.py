"""LangChain agent tools and security guardrails."""

from email_monitor.agent.context import ToolContext
from email_monitor.agent.security import PromptInjectionToolError, record_prompt_injection
from email_monitor.agent.tools import (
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
    "PromptInjectionToolError",
    "ToolContext",
    "build_book_appointment_tool",
    "build_cancel_appointment_tool",
    "build_find_client_tool",
    "build_list_available_slots_tool",
    "build_list_my_appointments_tool",
    "build_register_client_tool",
    "build_reschedule_appointment_tool",
    "build_scheduling_tools",
    "record_prompt_injection",
]
