"""Seat layout and inventory rules for the booking workflow."""


INITIAL_SOLD = {'A5', 'B2', 'B8', 'D3', 'D9', 'F4', 'F8', 'H1', 'H10', 'I4'}
GENERAL_CAPACITY = 28
MAX_SELECTION_QUANTITY = 4
SEAT_ROWS = 'ABCDEFGHIJ'
SEAT_COLUMNS = range(1, 11)
SEAT_IDS = frozenset(f'{row}{column}' for row in SEAT_ROWS for column in SEAT_COLUMNS)
