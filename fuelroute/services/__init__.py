class TripError(Exception):
    """Anything that stops a trip from being planned, with the HTTP status the API answers with."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
