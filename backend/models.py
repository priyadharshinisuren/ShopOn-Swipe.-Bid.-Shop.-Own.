from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, DateTime, ForeignKey, UniqueConstraint
from sqlalchemy.orm import declarative_base, sessionmaker

from config import DATABASE_URL
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False)
Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, index=True, nullable=False)
    name = Column(String, nullable=False)
    password = Column(String, nullable=False)
    points = Column(Integer, default=0)
    role = Column(String, default="buyer", server_default="buyer")  # buyer | seller
    address = Column(String, default="", server_default="")
    avatar = Column(String, default="", server_default="")

class Stream(Base):
    __tablename__ = "streams"
    id = Column(Integer, primary_key=True)
    title = Column(String)
    host = Column(String)
    video = Column(String)
    cover = Column(String)
    viewers = Column(Integer, default=0)
    owner_id = Column(Integer, nullable=True)
    status = Column(String, default="live", server_default="live")  # scheduled | live | ended
    starts_at = Column(DateTime, nullable=True)

class Item(Base):
    __tablename__ = "items"
    id = Column(Integer, primary_key=True)
    stream_id = Column(Integer, ForeignKey("streams.id"), index=True)
    title = Column(String)
    image = Column(String)
    start_price = Column(Integer)
    increment = Column(Integer)
    buy_now = Column(Integer)
    current_bid = Column(Integer, default=0)
    bid_count = Column(Integer, default=0)
    leader_id = Column(Integer, nullable=True)
    leader_name = Column(String, nullable=True)
    ends_at = Column(DateTime, index=True)
    duration = Column(Integer, default=30, server_default="30")
    category = Column(String, default="Collectibles", server_default="Collectibles", index=True)
    video = Column(String, default="", server_default="")
    status = Column(String, default="live", index=True)  # live | sold | ended

class Bid(Base):
    __tablename__ = "bids"
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey("items.id"))
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    amount = Column(Integer)
    created = Column(DateTime, default=datetime.utcnow)

class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    item_id = Column(Integer, ForeignKey("items.id"))
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    amount = Column(Integer)
    kind = Column(String)  # auction | buy_now
    seller_id = Column(Integer, nullable=True, index=True)
    status = Column(String, default="placed", server_default="placed")  # placed | packed | shipped | delivered
    courier = Column(String, default="", server_default="")
    tracking = Column(String, default="", server_default="")
    ship_to = Column(String, default="", server_default="")
    updated = Column(DateTime, default=datetime.utcnow)
    pay_status = Column(String, default="unpaid", server_default="unpaid")  # unpaid | paid
    rzp_order_id = Column(String, nullable=True, index=True)
    rzp_payment_id = Column(String, nullable=True)
    created = Column(DateTime, default=datetime.utcnow)

class Claim(Base):
    __tablename__ = "claims"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    key = Column(String)

class Cart(Base):
    __tablename__ = "cart"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    item_id = Column(Integer, ForeignKey("items.id"))

class Notification(Base):
    __tablename__ = "notifications"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    text = Column(String)
    created = Column(DateTime, default=datetime.utcnow)

class Post(Base):
    __tablename__ = "posts"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), index=True)
    caption = Column(String, default="")
    media = Column(String)
    kind = Column(String)  # image | video
    created = Column(DateTime, default=datetime.utcnow)

class Like(Base):
    __tablename__ = "likes"
    __table_args__ = (UniqueConstraint("post_id", "user_id"),)
    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, ForeignKey("posts.id"), index=True)
    user_id = Column(Integer, ForeignKey("users.id"))

class Comment(Base):
    __tablename__ = "comments"
    id = Column(Integer, primary_key=True)
    post_id = Column(Integer, ForeignKey("posts.id"), index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    text = Column(String)
    created = Column(DateTime, default=datetime.utcnow)

class Follow(Base):
    __tablename__ = "follows"
    __table_args__ = (UniqueConstraint("follower_id", "followed_id"),)
    id = Column(Integer, primary_key=True)
    follower_id = Column(Integer, ForeignKey("users.id"), index=True)
    followed_id = Column(Integer, ForeignKey("users.id"), index=True)
