from aiogram.fsm.state import State, StatesGroup

class MasterStates(StatesGroup):
    WAITING_PRICE = State()
    WAITING_MESSAGE = State()
    CONFIRM_COMPLETE = State()

class AdminStates(StatesGroup):
    WAITING_CARD = State()
    WAITING_NAME = State()