import asyncio
import logging
import math
from contextvars import ContextVar
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from radar_ai.core.errors import AIError
from radar_ai.schemas.contracts import ToolCall, Usage
from radar_ai.tools.definitions import external_toolset

log = logging.getLogger("radar_ai")
retry_after_header = ContextVar[str | None]("groq_retry_after", default=None)


def retry_delay(value):
    if value:
        try:
            delay = float(value)
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                now = datetime.now(UTC)
                delay = (retry_at.astimezone(UTC) - now).total_seconds()
            except (ValueError, TypeError, OverflowError):
                return 60
        if math.isfinite(delay):
            return max(1, delay)
    return 60


async def record_retry_header(response):
    if response.status_code == 429:
        retry_after_header.set(response.headers.get("Retry-After"))


def usage_of(result):
    u = result.usage

    return Usage(
        requests=u.requests, input_tokens=u.input_tokens, output_tokens=u.output_tokens
    )


class GroqProvider:
    def __init__(self, settings):
        self.s = settings
        self.client = None

    async def close(self):
        if self.client is not None:
            await self.client.close()

    def model(self, name):
        from groq import AsyncGroq
        from pydantic_ai.models.groq import GroqModel
        from pydantic_ai.providers.groq import GroqProvider as SDKProvider

        if self.client is None:
            self.client = AsyncGroq(
                api_key=self.s.groq_api_key.get_secret_value(),
                max_retries=0,
                http_client=httpx.AsyncClient(
                    trust_env=False, event_hooks={"response": [record_retry_header]}
                ),
            )
        return GroqModel(name, provider=SDKProvider(groq_client=self.client))

    async def _run(self, agent, *args, **kwargs):
        from groq import APIConnectionError, APITimeoutError
        from pydantic_ai import UsageLimits
        from pydantic_ai.exceptions import (
            ModelHTTPError,
            UnexpectedModelBehavior,
            UsageLimitExceeded,
        )

        header_token = retry_after_header.set(None)
        try:
            async with asyncio.timeout(self.s.ai_timeout_seconds):
                return await agent.run(
                    *args,
                    **kwargs,
                    usage_limits=UsageLimits(request_limit=1),
                    model_settings={
                        "max_tokens": self.s.ai_max_output_tokens,
                        "timeout": self.s.ai_timeout_seconds,
                    },
                )
        except ModelHTTPError as exc:
            status = exc.status_code
            log.warning("provider_http_error status=%s", status)
            if status == 429:
                raise AIError(
                    "PROVIDER_RATE_LIMIT", 429, retry_delay(retry_after_header.get())
                ) from None
            if status in {401, 403}:
                raise AIError("PROVIDER_AUTH_FAILED", 403) from None
            if status >= 500:
                raise AIError("PROVIDER_UNAVAILABLE", 503) from None
            raise AIError("PROVIDER_REJECTED", 502) from None
        except (TimeoutError, APITimeoutError):
            raise AIError("PROVIDER_TIMEOUT", 503) from None
        except APIConnectionError:
            raise AIError("PROVIDER_UNAVAILABLE", 503) from None
        except (UnexpectedModelBehavior, UsageLimitExceeded) as exc:
            log.warning("provider_output_invalid exception_type=%s", type(exc).__name__)
            raise AIError("MODEL_OUTPUT_INVALID", 502) from None
        except Exception as exc:
            # Never include upstream response bodies, prompts, or API keys in errors.
            if isinstance(exc, AIError):
                raise
            log.warning("provider_error exception_type=%s", type(exc).__name__)
            raise AIError("PROVIDER_ERROR", 502) from None
        finally:
            retry_after_header.reset(header_token)

    async def research(self, model, prompt):
        import re

        # Separate call: browser_search cannot be combined with structured output.
        try:
            async with httpx.AsyncClient(
                timeout=self.s.ai_timeout_seconds, trust_env=False
            ) as client:
                response = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": "Bearer "
                        + self.s.groq_api_key.get_secret_value()
                    },
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "tools": [{"type": "browser_search"}],
                        "tool_choice": "required",
                        "reasoning_effort": "low",
                        "max_completion_tokens": self.s.ai_max_output_tokens,
                    },
                )
        except httpx.HTTPError:
            raise AIError("PROVIDER_UNAVAILABLE", 503) from None
        if response.status_code == 429:
            raise AIError(
                "PROVIDER_RATE_LIMIT",
                429,
                retry_delay(response.headers.get("Retry-After")),
            )
        if response.status_code in {401, 403}:
            raise AIError("PROVIDER_AUTH_FAILED", 403)
        if response.status_code >= 500:
            raise AIError("PROVIDER_UNAVAILABLE", 503)
        if response.status_code != 200:
            raise AIError("PROVIDER_REJECTED", 502)
        try:
            data = response.json()
            message = data["choices"][0]["message"]
            content = message["content"] or ""
            usage = data["usage"]
            tools = message.get("executed_tools")
            urls = list(
                dict.fromkeys(
                    u.rstrip(".,;:")
                    for u in re.findall(r'https://[^\s<>\]")]+', content)
                )
            )[:6]
            return urls, Usage(
                requests=1,
                input_tokens=usage["prompt_tokens"],
                output_tokens=usage["completion_tokens"],
                tool_calls=len(tools) if isinstance(tools, list) else 0,
            )
        except (KeyError, TypeError, ValueError, IndexError):
            raise AIError("MODEL_OUTPUT_INVALID", 502) from None

    async def structured(self, model, prompt, output_type, context):
        from pydantic_ai import Agent, NativeOutput

        from radar_ai.prompts.manager import DISEASE_PLANNER_SYSTEM, SYSTEM

        agent = Agent(
            self.model(model),
            instructions=DISEASE_PLANNER_SYSTEM if context is None else SYSTEM,
            output_type=NativeOutput(output_type, strict=False),
            retries=0,
        )
        r = await self._run(agent, prompt)
        return r.output, usage_of(r)

    async def step(self, model, prompt, context, history=None, results=None):
        from pydantic_ai import Agent, DeferredToolRequests, DeferredToolResults
        from pydantic_ai.messages import ModelMessagesTypeAdapter

        from radar_ai.prompts.manager import SYSTEM

        agent = Agent(
            self.model(model),
            instructions=SYSTEM
            + " During search use permitted tools or return a short search summary. Do not output final clinical conclusions yet.",
            output_type=[str, DeferredToolRequests],
            toolsets=[external_toolset(context)],
            retries=0,
        )
        kwargs = {}
        if history is not None:
            kwargs["message_history"] = ModelMessagesTypeAdapter.validate_json(history)
            kwargs["deferred_tool_results"] = DeferredToolResults(calls=results)
        r = await self._run(agent, prompt if history is None else None, **kwargs)
        if isinstance(r.output, DeferredToolRequests):
            calls = [
                ToolCall(
                    id=c.tool_call_id, name=c.tool_name, arguments=c.args_as_dict()
                )
                for c in r.output.calls
            ]
            return (
                calls,
                ModelMessagesTypeAdapter.dump_json(r.all_messages()).decode(),
                usage_of(r),
            )
        return str(r.output), None, usage_of(r)
