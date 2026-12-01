"""Inventory backends for in-memory fixtures and MongoDB booking units of work."""
from copy import deepcopy

from .booking_rules import GENERAL_CAPACITY, INITIAL_SOLD
from .booking_schedule import window
from .catalog import SHOWS


class MemoryInventory:
    """Legacy shared fixture inventory and independent scheduled cycles."""

    def __init__(self):
        self.sold = INITIAL_SOLD.copy()
        self.remaining = GENERAL_CAPACITY
        self.cycle_inventories = {}

    def snapshot(self):
        return self.sold.copy(), self.remaining, deepcopy(self.cycle_inventories)

    def restore(self, snapshot):
        self.sold, self.remaining, self.cycle_inventories = snapshot

    def cycle_inventory(self, show_id):
        sale = window(show_id)
        inventory = self.cycle_inventories.get(show_id)
        if inventory is None or inventory['cycle'] != sale['cycle']:
            inventory = dict(cycle=sale['cycle'], sold=set(), remaining=GENERAL_CAPACITY)
            self.cycle_inventories[show_id] = inventory
        return inventory

    def sold_for(self, show_id):
        if window(show_id):
            return self.cycle_inventory(show_id)['sold']
        return self.sold

    def remaining_for(self, show_id):
        if window(show_id):
            return self.cycle_inventory(show_id)['remaining']
        return self.remaining

    def sell(self, show_id, seats, quantity):
        if window(show_id):
            inventory = self.cycle_inventory(show_id)
            if SHOWS[show_id]['kind'] == 'reserved':
                inventory['sold'].update(seats)
            else:
                inventory['remaining'] -= quantity
        elif SHOWS[show_id]['kind'] == 'reserved':
            self.sold.update(seats)
        else:
            self.remaining -= quantity

    def set_remaining(self, show_id, quantity):
        if window(show_id):
            self.cycle_inventory(show_id)['remaining'] = quantity
        else:
            self.remaining = quantity


class MongoInventory:
    """Inventory documents owned and flushed by the surrounding unit of work."""

    def __init__(self, documents):
        self.documents = documents

    def record(self, show_id):
        key = SHOWS[show_id]['schedule_id']
        sale = window(show_id)
        inventory = self.documents.get(key)
        if inventory is None or (sale and inventory.get('cycle') != sale['cycle']):
            inventory = dict(show_id=show_id, sold=[] if sale else sorted(INITIAL_SOLD),
                             remaining=GENERAL_CAPACITY, cycle=sale['cycle'] if sale else None)
            self.documents[key] = inventory
        return inventory

    def sold_for(self, show_id):
        return set(self.record(show_id)['sold'])

    def remaining_for(self, show_id):
        return self.record(show_id)['remaining']

    def sell(self, show_id, seats, quantity):
        inventory = self.record(show_id)
        if SHOWS[show_id]['kind'] == 'reserved':
            inventory['sold'] = sorted(set(inventory['sold']) | set(seats))
        else:
            inventory['remaining'] -= quantity

    def set_remaining(self, show_id, quantity):
        self.record(show_id)['remaining'] = quantity
