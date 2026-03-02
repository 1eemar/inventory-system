from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True)
    password = Column(String)
    role = Column(String)

    # 🔥 Separate relationships
    mrr_documents = relationship("MRR", back_populates="user")
    mris_documents = relationship("MRIS", back_populates="user")


class Item(Base):
    __tablename__ = "items"

    id = Column(Integer, primary_key=True)
    barcode = Column(String, unique=True)
    name = Column(String)
    unit_of_measure = Column(String)
    current_stock = Column(Float, default=0)
    opening_unit_cost = Column(Float, default=0)


# 🔥 MRIS HEADER

class MRIS(Base):
    __tablename__ = "mris"

    id = Column(Integer, primary_key=True)
    mris_number = Column(String, unique=True)
    date = Column(DateTime, default=datetime.utcnow)

    cost_center = Column(String)
    end_user = Column(String)
    reference = Column(String)

    created_by = Column(Integer, ForeignKey("users.id"))
    created_at = Column(DateTime, default=datetime.utcnow)

    # 🔥 MUST match User.mris_documents
    user = relationship("User", back_populates="mris_documents")

    items = relationship("MRISItem", back_populates="mris")


# 🔥 MRIS LINE ITEMS
class MRISItem(Base):
    __tablename__ = "mris_items"

    id = Column(Integer, primary_key=True)

    mris_id = Column(Integer, ForeignKey("mris.id"))
    item_id = Column(Integer, ForeignKey("items.id"))

    quantity = Column(Float)
    unit_cost = Column(Float)
    total_amount = Column(Float)

    mris = relationship("MRIS", back_populates="items")
    item = relationship("Item")

class MRR(Base):
    __tablename__ = "mrr"

    id = Column(Integer, primary_key=True)
    mrr_number = Column(String, unique=True)
    date = Column(DateTime, default=datetime.utcnow)

    supplier = Column(String)
    reference = Column(String)

    created_by = Column(Integer, ForeignKey("users.id"))
    created_at = Column(DateTime, default=datetime.utcnow)

    # 🔥 MUST match User.mrr_documents
    user = relationship("User", back_populates="mrr_documents")

    items = relationship("MRRItem", back_populates="mrr")


class MRRItem(Base):
    __tablename__ = "mrr_items"

    id = Column(Integer, primary_key=True)

    mrr_id = Column(Integer, ForeignKey("mrr.id"))
    item_id = Column(Integer, ForeignKey("items.id"))

    quantity = Column(Float)
    unit_cost = Column(Float)
    total_amount = Column(Float)

    mrr = relationship("MRR", back_populates="items")
    item = relationship("Item")