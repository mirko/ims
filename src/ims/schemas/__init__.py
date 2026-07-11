from .client import ClientSchema
from .invoice import InvoiceItemSchema, InvoiceSchema
from .periodic import PeriodicSchema
from .plugin import NumberGeneratorSchema, InvoiceTemplateSchema
from .item_preset import ItemPresetSchema
from .payment_notice import PaymentNoticeCreateSchema, PaymentNoticeSchema
from .text_preset import TextPresetSchema
from .user import UserSchema

__all__ = [
    "ClientSchema",
    "InvoiceItemSchema",
    "InvoiceSchema",
    "PeriodicSchema",
    "NumberGeneratorSchema",
    "InvoiceTemplateSchema",
    "ItemPresetSchema",
    "PaymentNoticeCreateSchema",
    "PaymentNoticeSchema",
    "TextPresetSchema",
    "UserSchema",
]


def apply_fields(entity, data: dict, fields: tuple[str, ...]) -> None:
    """Copy loaded schema data onto an ORM entity, restricted to `fields`.

    Replaces gen1's pattern of constructing ORM objects inside schemas and
    `DBSession.merge()`ing them, which silently wrote any field the client
    sent."""
    for name in fields:
        if name in data:
            setattr(entity, name, data[name])
