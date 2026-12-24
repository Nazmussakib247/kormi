"""Runs Python that an agent wrote, in a separate interpreter without files, network or other programs."""

SECONDS = 3
MEMORY = 60_000_000


def run(code):
    """Return what the code printed and whether it finished without an error."""
    try:
        import pydantic_monty as monty
    except ImportError:
        return "The code runner is not installed. Run: pip install pydantic-monty", False
    out = monty.CollectString()
    try:
        with monty.Monty(max_processes=1, request_timeout=SECONDS + 5) as pool:
            with pool.checkout(limits={"max_feed_duration_secs": SECONDS, "max_memory": MEMORY}) as session:
                session.feed_run(code, print_callback=out)
    except monty.MontyError as e:
        return f"{out.output}\n{e}".strip()[-3000:], False
    return out.output[:3000] or "It ran without an error and printed nothing.", True
