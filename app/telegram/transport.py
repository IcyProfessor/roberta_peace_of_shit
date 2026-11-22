from telethon import TelegramClient, events
from dotenv import load_dotenv
import os
from app.agent.conversation import process_message


load_dotenv()
api_id = os.getenv("TELEGRAM_API_ID")
api_hash = os.getenv("TELEGRAM_API_HASH")


client = TelegramClient('anon', api_id, api_hash)

@client.on(events.NewMessage(incoming=True))
async def my_event_handler(event):
    if not event.raw_text:
        return

    await client.send_read_acknowledge(event.chat_id)

    answer = await process_message(event.chat_id, event.raw_text)
        
    await event.respond(answer)

        
client.start()
client.run_until_disconnected()