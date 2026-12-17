from sqlmodel import Field, SQLModel


class StripeEventReceipt(SQLModel, table=True):
    event_id: str = Field(primary_key=True)
