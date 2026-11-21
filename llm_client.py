import os
import asyncio
from dotenv import load_dotenv
from openai import AsyncOpenAI

load_dotenv()

client = AsyncOpenAI(
    api_key=os.getenv("China_KEY"), 
    base_url=os.getenv("China_URL"),
)

async def generate_reply(history: list[dict[str, str]]) -> str:
    ans = await client.responses.create(
        model=os.getenv("LLM_MODEL"),
        input=history,
    )
    return ans.output_text



