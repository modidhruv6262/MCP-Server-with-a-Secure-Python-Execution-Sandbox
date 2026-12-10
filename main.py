import asyncio
from agent.assistant import run_agent_task


async def main():
    print("AI Developer Assistant (type 'exit' to quit)\n")
    while True:
        prompt = input("You> ").strip()
        if not prompt or prompt.lower() in {"exit", "quit"}:
            break
        answer = await run_agent_task(prompt)
        print(f"\nAssistant>\n{answer}\n")


if __name__ == "__main__":
    asyncio.run(main())
