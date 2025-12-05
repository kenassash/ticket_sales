from aiogram.filters import Filter
from aiogram.types import Message, CallbackQuery


class ChatTypeFilter(Filter):
    def __init__(self, chat_types: list[str]) -> None:
        self.chat_types = chat_types

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        # Support both Message and CallbackQuery events
        if isinstance(event, Message):
            return event.chat.type in self.chat_types
        if isinstance(event, CallbackQuery):
            # CallbackQuery may have message in private chat
            if event.message and event.message.chat:
                return event.message.chat.type in self.chat_types
        return False
