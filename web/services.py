"""Compose the shared booking workflow with the fixture and MongoDB repositories."""
from threading import RLock

from .booking_errors import FlowError as FlowError
from .booking_inventory import MemoryInventory
from .booking_store import MongoBookingMixin, durable
from .booking_workflow import BookingWorkflow
from .catalog import SHOWS as SHOWS
from .poster_catalog import WINTER_SHOWS as WINTER_SHOWS


class MockRepository(BookingWorkflow):
    """In-memory booking state for tests and simulation fixtures."""

    def __init__(self):
        self.lock = RLock()
        self.reset()

    def reset(self):
        """처음 상태로 · QA 테스트 훅 초기화도 사용 (Issue #6)"""
        with self.lock:
            self._set_initial_state()

    def _set_initial_state(self):
        self.attempts = {}
        self.bookings = {}
        self._inventory = MemoryInventory()
        self.queue_counter = 0
        self.admission_window = None
        self.admission_count = 0
        self.opens = {}
        self.scenarios = {}

    def active_users(self):
        return list(self.attempts)

    def active_attempts(self):
        return self.attempts.values()

    @property
    def sold(self):
        return self._inventory.sold

    @sold.setter
    def sold(self, value):
        self._inventory.sold = value

    @property
    def remaining(self):
        return self._inventory.remaining

    @remaining.setter
    def remaining(self, value):
        self._inventory.remaining = value

    @property
    def cycle_inventories(self):
        return self._inventory.cycle_inventories

    @cycle_inventories.setter
    def cycle_inventories(self, value):
        self._inventory.cycle_inventories = value

    def cycle_inventory(self, show_id):
        return self._inventory.cycle_inventory(show_id)

    def sold_for(self, show_id):
        return self._inventory.sold_for(show_id)

    def remaining_for(self, show_id):
        return self._inventory.remaining_for(show_id)

    def sell(self, show_id, seats, quantity):
        self._inventory.sell(show_id, seats, quantity)

    def set_remaining(self, show_id, quantity):
        self._inventory.set_remaining(show_id, quantity)

    def history(self, user):
        return [b for b in reversed(list(self.bookings.values())) if b['user'] == user]


class MongoRepository(MongoBookingMixin, BookingWorkflow):
    """Production workflow: every public operation uses authoritative MongoDB state."""

    current = durable(BookingWorkflow.current)
    opens_at = durable(BookingWorkflow.opens_at)
    booking = durable(BookingWorkflow.booking)
    scenario = durable(BookingWorkflow.scenario)
    scenario_context = durable(BookingWorkflow.scenario_context)

    advance_queue = durable(MongoBookingMixin.advance_queue)
    queue_status = durable(MongoBookingMixin.queue_status)
    sold_for = durable(MongoBookingMixin.sold_for)
    remaining_for = durable(MongoBookingMixin.remaining_for)
    history = durable(MongoBookingMixin.history)


repo = MongoRepository()
