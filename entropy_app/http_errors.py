"""HTTP-layer errors shared by request handlers and route modules."""


class RequestBodyError(ValueError):
    """Client request body could not be safely read or decoded."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status
