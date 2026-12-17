class Refused(Exception):
    """An action was not allowed. The message is written for, and safe to show to, the user."""


class RequestRefused(Exception):
    """Another system's request was not accepted and nothing was saved.

    The message is sent to that system, so it must not hold customer data.
    """

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
