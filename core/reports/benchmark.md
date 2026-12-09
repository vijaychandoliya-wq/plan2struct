# Benchmark: Python engine against p2s-core

Machine: arm64, Darwin 25.5.0, Python 3.14.4. Each model has 4 load cases (2 gravity, 2 seismic) and one diaphragm per storey. Times are wall-clock milliseconds for assembly, factorisation, every case solve, end forces and reactions of every element, and modal analysis.

| Model | Nodes | Elements | DOFs | Python static | Python modal | Rust static | Rust modal | Speed-up |
|---|---|---|---|---|---|---|---|---|
| 3 x 2 bays, 4 storeys | 60 | 116 | 156 | 40.9 | 6.5 | 0.6 | 0.2 | 57x |
| 6 x 4 bays, 10 storeys | 385 | 930 | 1080 | 336.9 | 58.2 | 7.8 | 5.3 | 30x |
| 10 x 8 bays, 20 storeys | 2079 | 5540 | 6000 | 2802.1 | 463.6 | 72.4 | 48.6 | 27x |
| 15 x 12 bays, 30 storeys | 6448 | 17850 | 18810 | 22614.6 | 3332.5 | 359.1 | 381.7 | 35x |
