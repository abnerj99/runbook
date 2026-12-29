import dramatiq
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import CurrentMessage

broker = RedisBroker(
    url="redis://localhost:6379/0"
)
dramatiq.set_broker(broker)


broker.add_middleware(CurrentMessage())