
from app.llm.llm_client import generate_reply


histories={}
       
async def process_message(chat_id: int, question: str) -> str:

    #ЗДЕСЬ СТРОИН ДЕБАУНС

    histories.setdefault(chat_id, []).append({"role": "user", "content" : question})
    answer = await generate_reply(histories[chat_id])
    histories[chat_id].append({"role": "assistant", "content" : answer})
    return answer
