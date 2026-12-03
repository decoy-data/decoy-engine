### Fixed (The unified slice raises the oracle's FPE checksum error text, PROP-FALLBACK E-F2, 2026-12-02)

With the native companion present, a failed FPE checksum raised different text in the unified slice than in the standard route. The full-frame handler and the out-of-core handler now build the message from the same per-code text the native route uses, kept in one place in `_strategies/_fpe.py`.
