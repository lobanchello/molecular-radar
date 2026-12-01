from pydantic_ai import Agent

agent = Agent(
    "groq:openai/gpt-oss-120b",
    instructions="You are a clinical research assistant. Answer briefly.",
)

result = agent.run_sync(
    "What is the primary purpose of Phase II clinical trials?"
)

print(result.output)
print(result.usage())
