"""A model proposes a single typed action. Only the graph can execute it."""

from contextvars import ContextVar
from typing import Literal

OPTIONS: ContextVar[frozenset[str] | None] = ContextVar("investigation_options", default=None)

from pydantic import BaseModel, ConfigDict, Field, model_validator

TOOLS = {
    "search": "Search Python source by a short reformulated description. Prefer local semantic search when prepared, otherwise native retrieval.",
    "exact": "Find case-sensitive literal text in committed Python files. No regex.",
    "files": "List matching Python paths using a path fragment. Use . for all.",
    "definition": "Locate a Python class or function by identifier or qualified name.",
    "callers": "Locate callers and references to a Python callable by symbol.",
    "callees": "Inspect functions called by a named Python function.",
    "imports": "Read import statements in an exact Python path.",
    "read": "Read the exact repository-relative Python path starting at the given 1-based line.",
    "finish": "Return a supported diagnosis with matching evidence IDs and one exact source quote per ID.",
    "abstain": "Escalate when the available code does not support a conclusion.",
}


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    tool: Literal[
        "search",
        "exact",
        "files",
        "definition",
        "callers",
        "callees",
        "imports",
        "read",
        "finish",
        "abstain",
    ]
    argument: str = Field(min_length=1, max_length=900)
    check: str = Field(min_length=1, max_length=160)
    line: int = Field(default=1, ge=1, le=2_000_000)
    citations: list[int] = Field(default_factory=list, max_length=6)
    quotes: list[str] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def valid(self):
        if self.tool not in {"finish", "abstain"} and len(self.argument) > 300:
            raise ValueError("Long tool argument")
        if self.tool != "read" and self.line != 1:
            raise ValueError("Unexpected position")
        if self.tool != "finish" and (self.citations or self.quotes):
            raise ValueError("Unexpected evidence")
        if any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in self.argument + self.check):
            raise ValueError("Invalid action text")
        return self


def declarations():
    from google.genai import types

    result = []
    for name, desc in TOOLS.items():
        if OPTIONS.get() is not None and name not in OPTIONS.get():
            continue
        params = {
            "argument": {
                "type": "string",
                "description": "Query, identifier, exact path, diagnosis or reason as appropriate. Plain text.",
            },
            "check": {
                "type": "string",
                "description": "Brief task or hypothesis label, up to 160 characters.",
            },
        }
        if name == "read":
            params["line"] = {"type": "integer", "description": "First source line (1-based)"}
        if name == "finish":
            params["citations"] = {"type": "array", "items": {"type": "integer"}}
            params["quotes"] = {
                "type": "array",
                "items": {"type": "string"},
                "description": "One verbatim source excerpt of 4 to 180 characters per citation in order.",
            }
        result.append(
            types.FunctionDeclaration(
                name=name,
                description=desc,
                parameters_json_schema={
                    "type": "object",
                    "properties": params,
                    "required": list(params),
                },
            )
        )
    return result


def config(system, output):
    from google.genai import types

    return types.GenerateContentConfig(
        system_instruction=system,
        max_output_tokens=output,
        tools=[types.Tool(function_declarations=declarations())],
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(mode="ANY")
        ),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )


def decode(response):
    calls = response.function_calls or []
    if len(calls) != 1 or not isinstance(calls[0].args, dict) or "tool" in calls[0].args:
        raise ValueError("Expected one function call")
    args = dict(calls[0].args)

    # Some JSON transports represent all numbers as floats.
    def integer(x):
        return int(x) if isinstance(x, float) and x.is_integer() else x

    if "line" in args:
        args["line"] = integer(args["line"])
    if isinstance(args.get("citations"), list):
        args["citations"] = [integer(i) for i in args["citations"]]
    return Action.model_validate({"tool": calls[0].name, **args})
