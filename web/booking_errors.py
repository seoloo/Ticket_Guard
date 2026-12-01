"""Expected booking errors returned to the client."""


class FlowError(Exception):
    def __init__(self, message, code='INVALID_STATE', status=400, redirect=None):
        self.message, self.code, self.status, self.redirect = message, code, status, redirect
