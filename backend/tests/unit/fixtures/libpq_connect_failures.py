"""libpq connect-failure messages, as psycopg 3 reports them (ported from the hybrid pipeline).

A failed connect has no SQLSTATE, so Vault types it by this text (#88).
"""

from __future__ import annotations

RETRYABLE_CONNECT = [
    'connection to server at "10.0.0.5", port 5432 failed: Connection refused'
    " (0x0000274D/10061)\n\tIs the server running on that host?",
    'connection to server on socket "/run/pg/.s.PGSQL.5432" failed: No such file or directory',
    'connection to server at "db", port 5432 failed: timeout expired',
    'connection to server at "db" failed: No route to host',
    'connection to server at "db" failed: Network is unreachable',
    "failed to resolve host 'db.internal': [Errno -3] Temporary failure in name resolution",
    'connection to server at "db" failed: FATAL:  the database system is starting up',
    'connection to server at "db" failed: FATAL:  the database system is shutting down',
    'connection to server at "db" failed: FATAL:  the database system is in recovery mode',
    'connection to server at "db" failed: FATAL:  sorry, too many clients already',
    'connection to server at "db" failed: FATAL:  too many connections for role "ingest"',
    'connection to server at "db" failed: FATAL:  remaining connection slots are reserved'
    " for roles with the SUPERUSER attribute",
    "server closed the connection unexpectedly\n\tThis probably means the server terminated"
    " abnormally",
    "could not receive data from server: Connection reset by peer",
]

CONFIG_CONNECT = {
    'connection to server at "db" failed: FATAL:  password authentication failed for user'
    ' "ingest"': "authentication",
    'connection to server at "db" failed: FATAL:  role "ghost" does not exist': "authentication",
    'connection to server at "db" failed: FATAL:  no pg_hba.conf entry for host "10.0.0.9",'
    ' user "ingest", database "ref", no encryption': "authentication",
    'connection to server at "db" failed: FATAL:  database "nosuch" does not exist':
        "unknown_database",
    'connection is bad: invalid sslmode value: "bogus"': "invalid_parameter",
    'connection to server at "db" failed: server does not support SSL, but SSL was required':
        "ssl",
    'connection to server at "db" failed: FATAL:  -c x requires a value': "invalid_parameter",
    'connection to server at "db" failed: FATAL:  invalid value for parameter "lock_timeout":'
    ' "abc"': "invalid_parameter",
    "connection to server failed: something nobody has classified yet": "refused",
}  # fmt: skip


def _merged(*attempts: str) -> str:
    """psycopg 3's message when every address of a host name failed: the last failure, then
    one '- host: ...' line per attempt."""
    lines = [
        f"connection failed: {attempts[-1]}",
        "Multiple connection attempts failed. All failures were:",
    ]
    lines += [
        f"- host: 'localhost', port: '5432', hostaddr: '{addr}': connection failed: {text}"
        for addr, text in zip(("::1", "127.0.0.1"), attempts, strict=False)
    ]
    return "\n".join(lines)  # fmt: skip


REFUSED6 = (
    'connection to server at "::1", port 5432 failed: Connection refused'
    " (0x0000274D/10061)\n\tIs the server running on that host and accepting TCP/IP"
    " connections?"
)
FATAL4 = 'connection to server at "127.0.0.1", port 5432 failed: FATAL:  '

MERGED_CONFIG = {
    _merged(REFUSED6, FATAL4 + 'password authentication failed for user "postgres"'):
        "authentication",
    _merged(REFUSED6, FATAL4 + 'database "nosuchdb" does not exist'): "unknown_database",
    _merged(REFUSED6, FATAL4 + 'role "ghost" does not exist'): "authentication",
    _merged(FATAL4 + 'password authentication failed for user "x"', REFUSED6):
        "authentication",
    _merged(REFUSED6, 'connection to server at "127.0.0.1" failed: server does not support'
            " SSL, but SSL was required"): "ssl",
}  # fmt: skip

MERGED_RETRYABLE = [
    _merged(REFUSED6, REFUSED6),
    _merged(REFUSED6, FATAL4 + "the database system is starting up"),
    _merged(REFUSED6, FATAL4 + 'too many connections for role "ingest"'),
    _merged(REFUSED6, FATAL4 + "remaining connection slots are reserved for roles with the"
            " SUPERUSER attribute"),
    FATAL4 + "out of memory\nDETAIL:  Failed on request of size 8192.",
    'connection to server at "db" failed: could not fork new process for connection: Resource'
    " temporarily unavailable",
    FATAL4 + "canceling authentication due to timeout",
    _merged(REFUSED6, FATAL4 + "canceling authentication due to timeout"),
]  # fmt: skip


NOT_ACCEPTING = [
    FATAL4 + "the database system is not accepting connections\nDETAIL:  Hot standby mode is"
    " disabled.",
    _merged(REFUSED6, FATAL4 + "the database system is not accepting connections"),
]
