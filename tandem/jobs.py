"""Work that can be sent to either device. Each function takes (index, size) and must not
touch files or start processes, because iOS allows neither."""


def montecarlo(i, size):
    import random
    r = random.Random(i).random
    n = size * 100_000
    hits = sum(1 for _ in range(n) if r() ** 2 + r() ** 2 < 1)
    return 4 * hits / n


def primes(i, size):
    lo = 1_000_000 + i * size * 4_000
    count = 0
    for n in range(lo | 1, lo + size * 4_000, 2):
        d = 3
        while d * d <= n:
            if n % d == 0:
                break
            d += 2
        else:
            count += 1
    return count


COLS, ROWS, TILE = 12, 8, 40


def fractal(i, size):
    """One tile of a Mandelbrot picture: TILE*TILE bytes, 0 = inside the set."""
    limit = 400 + size * 400
    col, row = i % COLS, i // COLS
    w, h = COLS * TILE, ROWS * TILE
    out = bytearray()
    for y in range(row * TILE, (row + 1) * TILE):
        ci = -1.15 + 2.3 * y / h
        for x in range(col * TILE, (col + 1) * TILE):
            c = complex(-2.35 + 3.45 * x / w, ci)
            z, n = 0j, 0
            while n < limit and z.real * z.real + z.imag * z.imag < 4:
                z = z * z + c
                n += 1
            out.append(0 if n == limit else 1 + int(254 * min(1.0, n / 400) ** 0.45))
    return bytes(out)


def matrix(i, size):
    import numpy as np
    rng = np.random.default_rng(i)
    n = 128 * size
    a = rng.random((n, n), dtype=np.float32)
    for _ in range(6):
        a = a @ a
        a /= a.max()
    return float(a.mean())


CATALOG = {
    "fractal": fractal,
    "montecarlo": montecarlo,
    "primes": primes,
    "matrix": matrix,
}


def compile_custom(source):
    """The user's own code: it must define task(i)."""
    ns = {"__name__": "tandem_custom"}
    exec(compile(source, "your code", "exec"), ns)
    fn = ns.get("task")
    if not callable(fn):
        raise ValueError("no_task")
    return fn


def call_custom(fn, i, _size):
    return fn(i)
