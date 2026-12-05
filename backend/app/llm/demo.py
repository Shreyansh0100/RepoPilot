import argparse
import asyncio

from app.core.config import get_settings
from app.llm.context_manager import build_context
from app.llm.factory import create_provider
from app.llm.structured_outputs import InvestigationPlan
from app.llm.token_manager import count_tokens
from app.prompts.loader import load_prompt


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("issue")
    parser.add_argument("--tool", action="store_true")
    args = parser.parse_args()
    s = get_settings()
    provider = create_provider(s)
    if args.tool:
        print(await provider.tool_demo(args.issue))
    else:
        system = load_prompt("planner")
        context = build_context(
            system,
            args.issue,
            [],
            s.llm_context_budget,
            lambda text: count_tokens(text, s.llm_model),
        )
        result = await provider.structured(system, context, InvestigationPlan)
        print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    asyncio.run(main())
