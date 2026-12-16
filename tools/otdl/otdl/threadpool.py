"""Bounded real-thread fan-out for the blocking downloaders."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Iterable, Sequence, TypeVar

T = TypeVar("T")
R = TypeVar("R")


class _Sentinel:
    def __repr__(self) -> str:  # pragma: no cover
        return "<error>"


ERROR = _Sentinel()


def run_blocking_in_threads(
    fn: Callable[[T], R],
    items: Sequence[T],
    max_workers: int = 6,
    on_error: str = "collect",
    on_progress: Callable[[int, int, T, R], None] | None = None,
) -> list[R | None]:
    """Map ``fn`` over ``items`` on ``max_workers`` OS threads.

    Results keep input order. With ``on_error="none"`` failures become ``None``
    so one dead link can never abort a run.
    """
    if not items:
        return []
    max_workers = max(1, min(max_workers, len(items)))
    results: list[R | None] = [None] * len(items)
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="otdl-dl") as pool:
        futures = {pool.submit(fn, item): i for i, item in enumerate(items)}
        done = 0
        for fut in as_completed(futures):
            idx = futures[fut]
            item = items[idx]
            try:
                value = fut.result()
            except Exception as exc:  # noqa: BLE001
                if on_error == "raise":
                    for f in futures:
                        f.cancel()
                    raise
                value = None
                if on_error == "collect":
                    results[idx] = None
                _ = exc
            else:
                results[idx] = value  # type: ignore[assignment]
            done += 1
            if on_progress:
                try:
                    on_progress(done, len(items), item, results[idx])  # type: ignore[arg-type]
                except Exception:  # noqa: BLE001 - progress callbacks are best-effort
                    pass
    return results


def run_iter_in_threads(
    fn: Callable[[T], R],
    items: Iterable[T],
    max_workers: int = 6,
) -> Iterable[tuple[T, R | None, Exception | None]]:
    """Same, but yields as they complete (for live logging)."""
    items = list(items)
    with ThreadPoolExecutor(max_workers=max(1, max_workers), thread_name_prefix="otdl") as pool:
        futures = {pool.submit(fn, item): item for item in items}
        for fut in as_completed(futures):
            item = futures[fut]
            try:
                yield item, fut.result(), None
            except Exception as exc:  # noqa: BLE001
                yield item, None, exc
