# Verification report

Engine p2s-core 0.1.0. Pass mark: every check within 0.1 %.

| ID | Problem | Reference | Checks | Largest error | Result |
|---|---|---|---|---|---|
| V01 | Cantilever, tip load, strong axis | Roark 8.1 case 1a | 3 | 7.1e-16 | pass |
| V02 | Cantilever, tip load, weak axis | Roark 8.1 case 1a | 2 | 6.1e-16 | pass |
| V03 | Cantilever, tip moment | Roark 8.1 case 3a | 2 | 4.2e-16 | pass |
| V04 | Cantilever, axial tip load | PL / EA | 1 | 2.5e-16 | pass |
| V05 | Cantilever, tip torque | TL / GJ | 1 | 2.0e-16 | pass |
| V06 | Cantilever, uniform load | Roark 8.1 case 2a | 3 | 6.4e-16 | pass |
| V07 | Cantilever, triangular load | Roark 8.1 case 2a | 2 | 5.8e-16 | pass |
| V08 | Simply supported beam, uniform load | Roark 8.1 case 2e | 4 | 9.4e-16 | pass |
| V09 | Simply supported beam, central point load | Roark 8.1 case 1e | 1 | 9.4e-16 | pass |
| V10 | Fixed-ended beam, uniform load | Roark 8.1 case 2d | 3 | 9.5e-16 | pass |
| V11 | Fixed-ended beam, off-centre point load | Roark 8.1 case 1d | 3 | 4.8e-16 | pass |
| V12 | Propped cantilever, uniform load | Roark 8.1 case 2c | 3 | 1.9e-16 | pass |
| V13 | Simply supported beam, partial uniform load | statics | 3 | 5.9e-16 | pass |
| V14 | Pin-ended member by end releases | Roark 8.1 case 2e | 4 | 2.8e-16 | pass |
| V15 | Two-span continuous beam, uniform load | three-moment equation | 3 | 3.4e-16 | pass |
| V16 | Portal frame sway, rigid beam | 2 x 12EI/h3 | 3 | 5.7e-6 | pass |
| V17 | Rigid diaphragm, translation and torsion | storey stiffness sums | 3 | 1.2e-15 | pass |
| V18 | One-storey frequencies, rigid diaphragm | Chopra 10 | 3 | 6.2e-16 | pass |
| V19 | Two-storey shear building frequencies | Chopra 10.2 | 6 | 4.7e-6 | pass |
| V20 | Inclined cantilever, local axes | Roark 8.1 case 1a | 2 | 1.7e-14 | pass |
| V21 | Cantilever, uniform distributed torque | tL2 / 2GJ | 2 | 1.3e-16 | pass |
| V22 | 3D frame equilibrium, all six components | statics | 6 | 2.8e-15 | pass |
| V23 | Column on a vertical spring, axial load | u = P / k | 3 | 4.5e-15 | pass |
| V24 | Cantilever on a rotational spring, tip load | Roark 8.1 case 1a + theta = M / k | 3 | 4.3e-16 | pass |
| V25 | Free beam on uniform springs, uniform load | w / k, no bending | 3 | 1.9e-13 | pass |

## Checks

| ID | Quantity | Expected | Computed | Error |
|---|---|---|---|---|
| V01 | tip uz | -2.730667e-3 | -2.730667e-3 | 4.8e-16 |
| V01 | tip ry | 1.024000e-3 | 1.024000e-3 | 4.2e-16 |
| V01 | root reaction Fz | 1.000000e1 | 1.000000e1 | 7.1e-16 |
| V02 | tip uy | 7.585185e-3 | 7.585185e-3 | 5.7e-16 |
| V02 | tip rz | 2.844444e-3 | 2.844444e-3 | 6.1e-16 |
| V03 | tip ry | 2.560000e-4 | 2.560000e-4 | 2.1e-16 |
| V03 | tip uz | -5.120000e-4 | -5.120000e-4 | 4.2e-16 |
| V04 | tip ux | 1.066667e-4 | 1.066667e-4 | 2.5e-16 |
| V05 | tip rx | 2.725946e-4 | 2.725946e-4 | 2.0e-16 |
| V06 | tip uz | -4.096000e-3 | -4.096000e-3 | 6.4e-16 |
| V06 | root reaction Fz | 4.000000e1 | 4.000000e1 | 3.6e-16 |
| V06 | root reaction |My| | 8.000000e1 | 8.000000e1 | 1.8e-16 |
| V07 | tip uz | -3.003733e-3 | -3.003733e-3 | 5.8e-16 |
| V07 | root reaction Fz | 2.000000e1 | 2.000000e1 | 3.6e-16 |
| V08 | mid-span uz | -2.160000e-3 | -2.160000e-3 | 8.0e-16 |
| V08 | end ry | 1.152000e-3 | 1.152000e-3 | 9.4e-16 |
| V08 | left reaction Fz | 3.000000e1 | 3.000000e1 | 2.4e-16 |
| V08 | right reaction Fz | 3.000000e1 | 3.000000e1 | 2.4e-16 |
| V09 | mid-span uz | -1.152000e-3 | -1.152000e-3 | 9.4e-16 |
| V10 | support My (hogging) | -6.000000e1 | -6.000000e1 | 2.4e-16 |
| V10 | mid-span My (sagging) | 3.000000e1 | 3.000000e1 | 9.5e-16 |
| V10 | mid-span uz | -8.640000e-4 | -8.640000e-4 | 2.5e-16 |
| V11 | left |My| | 2.666667e1 | 2.666667e1 | 2.7e-16 |
| V11 | right |My| | 1.333333e1 | 1.333333e1 | 1.3e-16 |
| V11 | left reaction Fz | 2.222222e1 | 2.222222e1 | 4.8e-16 |
| V12 | prop reaction Fz | 2.250000e1 | 2.250000e1 | 1.6e-16 |
| V12 | fixed-end reaction Fz | 3.750000e1 | 3.750000e1 | 1.9e-16 |
| V12 | fixed-end |My| | 4.500000e1 | 4.500000e1 | 1.6e-16 |
| V13 | left reaction Fz | 1.600000e1 | 1.600000e1 | 2.2e-16 |
| V13 | right reaction Fz | 8.000000e0 | 8.000000e0 | 1.1e-16 |
| V13 | mid-span My | 2.400000e1 | 2.400000e1 | 5.9e-16 |
| V14 | mid-span My | 4.500000e1 | 4.500000e1 | 0.0e0 |
| V14 | My at released start | 0.000000e0 | 0.000000e0 | 0.0e0 |
| V14 | My at released end | 0.000000e0 | -1.243450e-14 | 2.8e-16 |
| V14 | end reaction Fz | 3.000000e1 | 3.000000e1 | 0.0e0 |
| V15 | middle reaction Fz | 6.250000e1 | 6.250000e1 | 0.0e0 |
| V15 | end reaction Fz | 1.875000e1 | 1.875000e1 | 1.9e-16 |
| V15 | middle support My | -3.125000e1 | -3.125000e1 | 3.4e-16 |
| V16 | left top ux | 1.054687e-3 | 1.054693e-3 | 5.7e-6 |
| V16 | right top ux | 1.054687e-3 | 1.054688e-3 | 2.0e-12 |
| V16 | base shear, each column | 2.500000e1 | 2.500007e1 | 2.8e-6 |
| V17 | translation ux | 4.218750e-3 | 4.218750e-3 | 8.2e-16 |
| V17 | rotation rz | 1.395782e-4 | 1.395782e-4 | 9.7e-16 |
| V17 | corner (3, 2) uy from rotation | 4.187345e-4 | 4.187345e-4 | 1.2e-15 |
| V18 | omega 1 | 3.442652e1 | 3.442652e1 | 6.2e-16 |
| V18 | omega 2 | 3.442652e1 | 3.442652e1 | 6.2e-16 |
| V18 | omega 3 | 6.429101e1 | 6.429101e1 | 2.2e-16 |
| V19 | omega 1 | 4.255352e1 | 4.255332e1 | 4.7e-6 |
| V19 | omega 2 | 4.255352e1 | 4.255336e1 | 3.7e-6 |
| V19 | omega 3 | 7.518708e1 | 7.518693e1 | 2.0e-6 |
| V19 | omega 4 | 1.114066e2 | 1.114063e2 | 2.3e-6 |
| V19 | omega 5 | 1.114066e2 | 1.114064e2 | 1.6e-6 |
| V19 | omega 6 | 1.968423e2 | 1.968422e2 | 8.2e-7 |
| V20 | deflection normal to member | 5.333333e-3 | 5.333333e-3 | 1.7e-14 |
| V20 | extension along member | 1.333333e-4 | 1.333333e-4 | 3.7e-15 |
| V21 | tip rx | 8.177837e-4 | 8.177837e-4 | 1.3e-16 |
| V21 | root reaction |Mx| | 1.200000e1 | 1.200000e1 | 0.0e0 |
| V22 | sum Fx | 0.000000e0 | 6.750156e-14 | 2.2e-16 |
| V22 | sum Fy | 0.000000e0 | -1.172396e-13 | 3.8e-16 |
| V22 | sum Fz | 0.000000e0 | 0.000000e0 | 0.0e0 |
| V22 | sum Mx | 0.000000e0 | -3.126388e-13 | 2.8e-15 |
| V22 | sum My | 0.000000e0 | 2.842171e-13 | 2.5e-15 |
| V22 | sum Mz | 0.000000e0 | -2.131628e-13 | 1.9e-15 |
| V23 | foot settlement | -2.500000e-3 | -2.500000e-3 | 3.8e-15 |
| V23 | head settlement | -2.660000e-3 | -2.660000e-3 | 3.7e-15 |
| V23 | spring force (reaction Fz) | 2.000000e2 | 2.000000e2 | 4.5e-15 |
| V24 | foot rotation magnitude | 7.500000e-4 | 7.500000e-4 | 4.3e-16 |
| V24 | tip drift = flexure + rigid rotation | 7.050000e-3 | 7.050000e-3 | 0.0e0 |
| V24 | spring moment (reaction My) | 4.500000e1 | 4.500000e1 | 1.6e-16 |
| V25 | mid settlement | -4.000000e-3 | -4.000000e-3 | 1.3e-13 |
| V25 | end settlement | -4.000000e-3 | -4.000000e-3 | 1.9e-13 |
| V25 | beam moment | 0.000000e0 | 1.647361e-12 | 1.8e-14 |
