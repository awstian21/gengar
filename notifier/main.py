import asyncio
from notifier.telegram_bot import start_notifier

if __name__ == "__main__":
    asyncio.run(start_notifier())
