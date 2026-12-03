def parse_exit_code(wait_result: int | dict) -> int:
    if isinstance(wait_result, int):
        return wait_result
    if isinstance(wait_result, dict):
        status_code = wait_result.get("StatusCode")
        if isinstance(status_code, int):
            return status_code
        raise RuntimeError(
            f"Unexpected container wait result format: "
            f"dict without integer StatusCode: {wait_result}"
        )
    raise RuntimeError(
        f"Unexpected container wait result type: "
        f"{type(wait_result).__name__}: {wait_result}"
    )


def read_capped_stream(stream, limit: int) -> tuple[str, bool]:
    """Read an iterable of bytes, returning at most ``limit`` bytes of text.

    Docker log and archive streams are generators. Reading them in full to
    enforce a size after the fact defeats the purpose of the cap, so the
    caller gets the bounded prefix and a flag saying whether data was left
    behind. The stream is closed on every path.
    """
    if stream is None:
        return "", False
    if isinstance(stream, str):
        stream = [stream.encode()]
    elif isinstance(stream, (bytes, bytearray, memoryview)):
        stream = [bytes(stream)]

    chunks: list[bytes] = []
    total = 0
    truncated = False
    try:
        for chunk in stream:
            if not chunk:
                continue
            if isinstance(chunk, str):
                chunk = chunk.encode()
            else:
                chunk = bytes(chunk)

            remaining = limit - total
            if remaining <= 0:
                truncated = True
                break
            if len(chunk) > remaining:
                chunks.append(chunk[:remaining])
                total += remaining
                truncated = True
                break
            chunks.append(chunk)
            total += len(chunk)
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()

    return b"".join(chunks).decode(errors="replace"), truncated


def truncation_note(label: str, limit: int) -> str:
    """The marker appended when a captured stream is truncated."""
    return f"[ferry] {label} truncated at {limit} bytes"
