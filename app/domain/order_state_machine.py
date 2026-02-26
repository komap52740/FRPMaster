from app.models.order import OrderStatus

ALLOWED_TRANSITIONS = {
    OrderStatus.NEW: [
        OrderStatus.PRICE_NEGOTIATION,
        OrderStatus.CANCELLED
    ],
    OrderStatus.PRICE_NEGOTIATION: [
        OrderStatus.WAITING_PRICE_CONFIRMATION,
        OrderStatus.CANCELLED
    ],
    OrderStatus.WAITING_PRICE_CONFIRMATION: [
        OrderStatus.WAITING_PAYMENT,
        OrderStatus.CANCELLED
    ],
    OrderStatus.WAITING_PAYMENT: [
        OrderStatus.PAYMENT_SENT,
        OrderStatus.CANCELLED
    ],
    OrderStatus.PAYMENT_SENT: [
        OrderStatus.IN_PROGRESS,
        OrderStatus.CANCELLED
    ],
    OrderStatus.IN_PROGRESS: [
        OrderStatus.COMPLETED,
        OrderStatus.CANCELLED
    ],
    OrderStatus.COMPLETED: [],
    OrderStatus.CANCELLED: []
}

def can_transition(from_status: OrderStatus, to_status: OrderStatus) -> bool:
    return to_status in ALLOWED_TRANSITIONS.get(from_status, [])