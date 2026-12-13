"""Raster registration and change grouping. Coordinates are in overlay pixels."""
from __future__ import annotations


def translation(a, b, limit):
    """Find a translation of b onto a. Verify projection correlations in 2D.

    Unlike a full-resolution 2D FFT this needs very little scratch space even
    on architectural sheets. Don't register unrelated drawings on weak evidence.
    """
    import numpy as np

    def candidates(axis):
        x, y = a.sum(axis), b.sum(axis)
        n = 1 << (len(x) + len(y) - 1).bit_length()
        corr = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(y, n).conj(), n)
        r = min(limit, len(x) - 1)
        offsets = np.arange(-r, r + 1)
        best = offsets[np.argsort(corr[offsets])[-4:]]
        return sorted({0, *map(int, best)}, key=abs)

    count = int(b.sum())
    if not count or not a.any() or np.array_equal(a, b):
        return 0, 0
    # Sample the same ink pixels for every score, including the unshifted pair.
    h, w = b.shape
    stride = max(1, count // 50000)
    if stride == 1:
        yy, xx = b.nonzero()
    else:
        rows = b.sum(axis=1, dtype=np.int64).cumsum()
        target = np.arange(0, count, stride)
        yy = np.searchsorted(rows, target, side='right')
        xx = np.empty_like(yy)
        for row in np.unique(yy):
            lo, hi = np.searchsorted(yy, [row, row + 1])
            xx[lo:hi] = np.flatnonzero(b[row])[target[lo:hi] - (rows[row - 1] if row else 0)]

    def score(dx, dy):
        x, y = xx + dx, yy + dy
        valid = (x >= 0) & (x < w) & (y >= 0) & (y < h)
        return int(a[y[valid], x[valid]].sum())

    xs, ys = candidates(0), candidates(1)
    dx, dy = max(((i, j) for i in xs for j in ys), key=lambda p: score(*p))
    best = score(dx, dy)
    if best >= 0.25 * len(xx) and best > score(0, 0) + 0.02 * len(xx):
        return dx, dy
    return 0, 0


def regions(mask, tile):
    """Group neighboring occupied tiles, then tighten boxes to actual ink."""
    import numpy as np
    rows = np.logical_or.reduceat(mask, np.arange(0, mask.shape[0], tile), axis=0)
    grid = np.logical_or.reduceat(rows, np.arange(0, mask.shape[1], tile), axis=1)
    boxes = []
    for y, x in zip(*grid.nonzero()):
        if not grid[y, x]:
            continue
        stack = [(int(x), int(y))]
        grid[y, x] = False
        x0, y0, x1, y1 = mask.shape[1], mask.shape[0], 0, 0
        while stack:
            i, j = stack.pop()
            u, v = i * tile, j * tile
            ys, xs = mask[v:v + tile, u:u + tile].nonzero()
            x0, y0 = min(x0, u + int(xs.min())), min(y0, v + int(ys.min()))
            x1, y1 = max(x1, u + int(xs.max()) + 1), max(y1, v + int(ys.max()) + 1)
            for r in range(max(0, j - 1), min(grid.shape[0], j + 2)):
                for c in range(max(0, i - 1), min(grid.shape[1], i + 2)):
                    if grid[r, c]:
                        grid[r, c] = False
                        stack.append((c, r))
        boxes.append((x0, y0, x1, y1))
    return boxes
