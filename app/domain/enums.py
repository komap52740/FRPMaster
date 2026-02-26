from enum import Enum

class OrderStatus(str, Enum):
    NEW = "NEW"
    NEGOTIATION = "NEGOTIATION"   # или PRICE_NEGOTIATION
    WAITING_PRICE_CONFIRMATION = "WAITING_PRICE_CONFIRMATION"
    WAITING_PAYMENT = "WAITING_PAYMENT"
    PAYMENT_SENT = "PAYMENT_SENT"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"

    @classmethod
    def allowed_transitions(cls, from_status, to_status):
        transitions = {
            cls.NEW: [cls.NEGOTIATION, cls.CANCELLED],
            cls.NEGOTIATION: [cls.WAITING_PRICE_CONFIRMATION, cls.CANCELLED],
            cls.WAITING_PRICE_CONFIRMATION: [cls.WAITING_PAYMENT, cls.NEGOTIATION, cls.CANCELLED],
            cls.WAITING_PAYMENT: [cls.PAYMENT_SENT, cls.CANCELLED],
            cls.PAYMENT_SENT: [cls.IN_PROGRESS, cls.WAITING_PAYMENT],
            cls.IN_PROGRESS: [cls.COMPLETED],
            cls.COMPLETED: [],
            cls.CANCELLED: [],
        }
        return to_status in transitions.get(from_status, [])