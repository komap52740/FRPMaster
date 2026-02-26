from aiogram.fsm.state import State, StatesGroup

class ClientStates(StatesGroup):
    WAITING_MODEL = State()
    WAITING_PHOTO = State()
    WAITING_ADD_MORE = State()
    WAITING_FOR_MASTER = State()
    PRICE_NEGOTIATION = State()
    WAITING_PRICE_CONFIRMATION = State()
    WAITING_PAYMENT_PROOF = State()
    CHAT = State()