class KnownToolError(Exception):
    """Raised by tools for expected, user-explainable failures."""

    def __init__(self, message: str, code: str = "tool_error", retryable: bool = False):
        super().__init__(message)
        self.message, self.code, self.retryable = message, code, retryable
