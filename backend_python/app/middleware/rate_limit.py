"""Thread-safe sliding-window login rate limiter."""

from collections import defaultdict, deque
import threading
import time

from app.utils.exceptions import RateLimitError


class LoginRateLimiter:
    """Sliding-window rate limiter keyed by (client_ip, email) and client_ip."""

    def __init__(self, max_attempts: int = 10, window_seconds: int = 900) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._account_attempts: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._ip_attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def configure(self, max_attempts: int, window_seconds: int) -> None:
        with self._lock:
            self.max_attempts = max_attempts
            self.window_seconds = window_seconds

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    def check(self, client_ip: str, email: str) -> None:
        """Raise RateLimitError if either account or IP threshold has been exceeded."""
        now = time.monotonic()
        ip_limit = self.max_attempts * 3
        key = (client_ip, email.lower())

        with self._lock:
            acct_bucket = self._account_attempts[key]
            ip_bucket = self._ip_attempts[client_ip]
            self._prune(acct_bucket, now)
            self._prune(ip_bucket, now)

            if len(acct_bucket) >= self.max_attempts or len(ip_bucket) >= ip_limit:
                raise RateLimitError()

    def record_failure(self, client_ip: str, email: str) -> None:
        """Record a failed login attempt."""
        now = time.monotonic()
        key = (client_ip, email.lower())
        with self._lock:
            self._prune(self._account_attempts[key], now)
            self._prune(self._ip_attempts[client_ip], now)
            self._account_attempts[key].append(now)
            self._ip_attempts[client_ip].append(now)

    def reset(self, client_ip: str, email: str) -> None:
        """Clear failed attempts for an account+IP pair after successful login."""
        key = (client_ip, email.lower())
        with self._lock:
            self._account_attempts.pop(key, None)

    def clear_all(self) -> None:
        """Reset all tracked rate-limit buckets (for testing)."""
        with self._lock:
            self._account_attempts.clear()
            self._ip_attempts.clear()


login_rate_limiter = LoginRateLimiter()
