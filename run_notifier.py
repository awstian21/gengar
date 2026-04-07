import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import asyncio
from notifier.telegram_bot import start_notifier

if __name__ == "__main__":
    asyncio.run(start_notifier())
